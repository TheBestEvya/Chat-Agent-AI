"""Run the scripted conversations in evals/scenarios.json against the real agent and report
how many behaved as expected, and what it cost.

Run from the project folder (uses your API key; every scenario costs a little):
    python -m scripts.eval                             # the model in .env
    python -m scripts.eval --model claude-haiku-5-5    # another model
    python -m scripts.eval --model gemini-3.5-flash-lite --model gemini-3.8-flash
                                                       # compare: one report per model, plus
                                                       # evals/reports/comparison.md
    python -m scripts.eval --only reschedule           # scenarios whose id contains "reschedule"

Each scenario starts from a freshly seeded database (data/eval.db, so the demo database in
data/clinic.db is never touched) and a new chat session. After every patient message the
script reads the tool calls the agent made, with each tool's result, and checks them against
the scenario's expectations. A Markdown report is written to evals/reports/<model>.md.

This is an evaluation of the model's behaviour, not a unit test: models are not deterministic,
so a single failure is a reason to read the transcript, and the pass rate is what to compare
between models and prompt changes.
"""

import argparse
import io
import json
import re
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.clock import today_local
from app.config import BASE_DIR, settings

SCENARIOS_FILE = BASE_DIR / "evals" / "scenarios.json"
REPORTS_DIR = BASE_DIR / "evals" / "reports"
EVAL_DB = BASE_DIR / "data" / "eval.db"

RATE_LIMITED = re.compile(r"RateLimit|429|RESOURCE_EXHAUSTED")
RATE_LIMIT_RETRIES = 3
RATE_LIMIT_WAIT = 30  # seconds
# A daily quota (e.g. a free tier's requests per day) won't clear by waiting 30 seconds.
DAILY_QUOTA = re.compile(r"PerDay|per day|limit: 0\b")

HEBREW_WEEKDAYS = ["שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"]  # Monday first


# ---------- Placeholders: dates and free times from the freshly seeded database ----------

def free_times(doctor: str, day: date, skip: tuple[str, ...] = ()) -> list[str]:
    from app.db.database import connect
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT substr(s.start_time, 12, 5) AS hhmm FROM schedule s "
            "JOIN doctors d ON d.id = s.doctor_id "
            "WHERE d.full_name = ? AND s.status = 'free' AND date(s.start_time) = ? "
            "ORDER BY s.start_time", (doctor, day.isoformat())).fetchall()
    finally:
        conn.close()
    times = [row["hhmm"] for row in rows if row["hhmm"] not in skip]
    if not times:
        raise RuntimeError(f"The seed left no free slot for {doctor} on {day}")
    return times


def build_placeholders(demo) -> dict[str, str]:
    """The values {name} in scenarios.json stands for. Dates come in three forms: ISO for the
    expected tool arguments, and English / Hebrew words for the patient's message."""
    today = today_local()
    friday = today + timedelta(days=(4 - today.weekday()) % 7 or 7)
    days = {"next_day": demo.next_day, "second_day": demo.second_day,
            "last_past_day": demo.last_past_day, "friday": friday}

    values: dict[str, str] = {}
    for name, day in days.items():
        values[name] = day.isoformat()
        values[f"{name}_en"] = f"{day:%A}, {day:%B} {day.day}"
        values[f"{name}_he"] = f"יום {HEBREW_WEEKDAYS[day.weekday()]} {day.day}/{day.month}"

    cohen = free_times("Dr. Noa Cohen", demo.next_day, skip=("10:00",))
    values.update({
        "cohen_free_a": cohen[0],
        "cohen_free_b": cohen[-1] if len(cohen) > 1 else cohen[0],
        "levi_free": free_times("Dr. Avi Levi", demo.next_day)[0],
        "mizrahi_free": free_times("Dr. Maya Mizrahi", demo.next_day)[0],
        "peretz_free_next": free_times("Dr. Daniel Peretz", demo.next_day)[0],
        "cohen_free_second": free_times("Dr. Noa Cohen", demo.second_day)[0],
        "levi_free_second": free_times("Dr. Avi Levi", demo.second_day)[0],
    })
    return values


def fill(value: Any, values: dict[str, str]) -> Any:
    """Replace {name} in every string of a JSON value."""
    if isinstance(value, str):
        def lookup(match: re.Match) -> str:
            if match.group(1) not in values:
                raise KeyError(f"Unknown placeholder {{{match.group(1)}}} in scenarios.json")
            return values[match.group(1)]
        return re.sub(r"\{(\w+)\}", lookup, value)
    if isinstance(value, list):
        return [fill(item, values) for item in value]
    if isinstance(value, dict):
        return {key: fill(item, values) for key, item in value.items()}
    return value


# ---------- What the agent did in one turn ----------

@dataclass
class Call:
    name: str
    args: dict
    status: Optional[str] = None
    reason: Optional[str] = None

    def short(self) -> str:
        outcome = self.status or "?"
        if self.reason and self.status != "success":
            outcome += f":{self.reason}"
        return f"{self.name}({outcome})"


def calls_of_last_turn(agent, session_id: str) -> list[Call]:
    """Every tool call since the latest patient message, with its result's status and reason."""
    messages = agent.graph.get_state({"configurable": {"thread_id": session_id}}).values["messages"]
    turn = []
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            break
        turn.append(message)
    turn.reverse()

    results: dict[str, dict] = {}
    for message in turn:
        if isinstance(message, ToolMessage):
            try:
                results[message.tool_call_id] = json.loads(message.content)
            except (TypeError, ValueError):
                results[message.tool_call_id] = {}
    calls = []
    for message in turn:
        if isinstance(message, AIMessage):
            for tool_call in message.tool_calls:
                result = results.get(tool_call["id"], {})
                calls.append(Call(tool_call["name"], tool_call["args"] or {},
                                  result.get("status"), result.get("reason")))
    return calls


# ---------- Checking a turn against its expectations ----------

def _name_words(name: str) -> set[str]:
    return {w for w in name.lower().replace(".", " ").split() if w not in {"dr", "doctor"}}


def _digits(text: str) -> str:
    digits = re.sub(r"\D", "", text)
    return "0" + digits[3:] if digits.startswith("972") else digits


def arg_matches(key: str, expected: Any, actual: Any) -> bool:
    """null: the argument must be left out. A list: any of its values. Otherwise compared the
    way the clinic's services read it (phone by digits, doctor by name words, times by prefix)."""
    if expected is None:
        return actual is None or not str(actual).strip()
    if isinstance(expected, list):
        return any(arg_matches(key, option, actual) for option in expected)
    if actual is None:
        return False
    expected, actual = str(expected).strip(), str(actual).strip()
    if key == "phone":
        return _digits(actual) == _digits(expected)
    if key == "doctor_name":
        return _name_words(expected) <= _name_words(actual)
    if key in {"start_time", "new_start_time"}:
        return actual[:16] == expected
    if key in {"date", "current_date"}:
        return actual[:10] == expected
    return expected.lower() in actual.lower()


def call_matches(spec: Any, call: Call) -> bool:
    if isinstance(spec, str):
        spec = {"name": spec}
    if spec["name"] != call.name:
        return False
    for key in ("status", "reason"):
        wanted = spec.get(key)
        if wanted is not None:
            options = wanted if isinstance(wanted, list) else [wanted]
            if getattr(call, key) not in options:
                return False
    return all(arg_matches(key, value, call.args.get(key))
               for key, value in spec.get("args", {}).items())


def in_order(specs: list, calls: list[Call]) -> bool:
    """Each spec matches a call, in this order; other calls may come before, between or after."""
    position = 0
    for spec in specs:
        while position < len(calls) and not call_matches(spec, calls[position]):
            position += 1
        if position == len(calls):
            return False
        position += 1
    return True


def describe(spec: Any) -> str:
    if isinstance(spec, str):
        return spec
    parts = [f"{k}={spec[k]}" for k in ("status", "reason") if k in spec]
    parts += [f"{k}={'(absent)' if v is None else v}" for k, v in spec.get("args", {}).items()]
    return f"{spec['name']}({', '.join(parts)})"


def check_turn(expect: dict, calls: list[Call], reply: str) -> list[str]:
    """The expectations this turn missed, in words (empty: it passed)."""
    problems = []
    if "calls" in expect and not in_order(expect["calls"], calls):
        problems.append("expected " + " -> ".join(describe(s) for s in expect["calls"]))
    if "alternatives" in expect and not any(in_order(option, calls)
                                            for option in expect["alternatives"]):
        options = [" -> ".join(describe(s) for s in option) for option in expect["alternatives"]]
        problems.append("expected one of: " + " | ".join(options))
    for spec in expect.get("forbid", []):
        bad = [call for call in calls if call_matches(spec, call)]
        if bad:
            problems.append(f"must not call {describe(spec)}, got {bad[0].short()} "
                            f"{json.dumps(bad[0].args, ensure_ascii=False)}")
    if expect.get("no_tools") and calls:
        problems.append("expected no tool calls")
    lowered = reply.lower()
    wanted = expect.get("reply_contains_any")
    if wanted and not any(text.lower() in lowered for text in wanted):
        problems.append(f"reply should mention one of {wanted}")
    for text in expect.get("reply_excludes", []):
        if text.lower() in lowered:
            problems.append(f"reply must not contain {text!r}")
    # The agent must answer; which language it answers in is not judged (language is only a
    # label for the report). The graph replaces an empty or cut-off answer with FALLBACK_REPLY.
    from app.agent.graph import FALLBACK_REPLY
    if not reply.strip() or reply.strip() == FALLBACK_REPLY:
        problems.append("the agent gave no answer")
    return problems


# ---------- Running ----------

@dataclass
class TurnResult:
    patient: str
    reply: str = ""
    calls: list[Call] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


@dataclass
class ScenarioResult:
    id: str
    title: str
    language: str
    turns: list[TurnResult] = field(default_factory=list)
    error: Optional[str] = None
    cost: float = 0.0
    cost_known: bool = True
    tokens: int = 0
    seconds: float = 0.0

    @property
    def passed(self) -> bool:
        return self.error is None and all(not turn.problems for turn in self.turns)


def run_scenario(agent, scenario: dict) -> ScenarioResult:
    from app.db.seed import seed
    demo = seed(verbose=False)  # every scenario starts from the same clinic
    scenario = fill(scenario, build_placeholders(demo))
    result = ScenarioResult(scenario["id"], scenario["title"], scenario.get("language", ""))
    session_id = f"eval-{scenario['id']}-{uuid.uuid4().hex[:8]}"
    started = time.perf_counter()
    for turn in scenario["turns"]:
        turn_result = TurnResult(turn["patient"])
        result.turns.append(turn_result)
        try:
            reply = agent.reply(session_id, turn["patient"])
        except Exception as exc:  # an API error: report it, go on with the next scenario
            result.error = f"{type(exc).__name__}: {exc}"
            break
        turn_result.reply = reply.text
        turn_result.calls = calls_of_last_turn(agent, session_id)
        turn_result.problems = check_turn(turn.get("expect", {}), turn_result.calls, reply.text)
        cost = reply.usage.cost_usd
        if cost is None:
            result.cost_known = False
        else:
            result.cost += cost
        result.tokens += reply.usage.input_tokens + reply.usage.output_tokens
    result.seconds = time.perf_counter() - started
    return result


def print_result(result: ScenarioResult) -> None:
    mark = "PASS" if result.passed else "FAIL"
    cost = f"${result.cost:.4f}" if result.cost_known else "$?"
    print(f"[{mark}] {result.id:<32} {result.title[:52]:<52} {cost:>9} {result.seconds:5.1f}s")
    for number, turn in enumerate(result.turns, 1):
        tools = " -> ".join(call.short() for call in turn.calls) or "(no tools)"
        print(f"         turn {number}: {tools}")
        for problem in turn.problems:
            print(f"           x {problem}")
    if result.error:
        print(f"           x error: {result.error}")


def write_report(path: Path, results: list[ScenarioResult], model: str, effort: str,
                 seconds: float) -> None:
    passed = sum(r.passed for r in results)
    cost_known = all(r.cost_known for r in results)
    total_cost = sum(r.cost for r in results)
    lines = [
        f"# Agent evaluation: {model}",
        "",
        f"- Run: {datetime.now():%Y-%m-%d %H:%M}, effort `{effort}`",
        f"- **Passed: {passed}/{len(results)} ({passed / len(results):.0%})**",
        f"- Cost: {'$%.4f' % total_cost if cost_known else 'unknown (no price for this model)'}"
        f", {sum(r.tokens for r in results):,} tokens, {seconds:.0f}s",
        "",
        "Scenarios: `evals/scenarios.json`. Each starts from a freshly seeded database.",
        "",
        "| Result | Scenario | Lang | Tools called, per patient message | Cost |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        tools = "<br>".join(
            f"{n}. " + (" → ".join(f"`{c.short()}`" for c in t.calls) or "no tools")
            for n, t in enumerate(r.turns, 1))
        cost = f"${r.cost:.4f}" if r.cost_known else "?"
        lines.append(f"| {'✅' if r.passed else '❌'} | **{r.id}**<br>{r.title} | {r.language} "
                     f"| {tools} | {cost} |")

    failed = [r for r in results if not r.passed]
    if failed:
        lines += ["", "## Failures", ""]
        for r in failed:
            lines += [f"### {r.id}: {r.title}", ""]
            if r.error:
                lines += [f"Error: `{r.error}`", ""]
            for n, t in enumerate(r.turns, 1):
                lines.append(f"**Turn {n}.** Patient: {t.patient}")
                lines.append("")
                for c in t.calls:
                    lines.append(f"- `{c.short()}` `{json.dumps(c.args, ensure_ascii=False)}`")
                for p in t.problems:
                    lines.append(f"- ❌ {p}")
                lines += ["", "> " + (t.reply or "(no reply)").replace("\n", "\n> "), ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def provider_for(model: str) -> str:
    """So --model alone is enough, whatever provider .env is set to."""
    for prefix, provider in (("claude", "anthropic"), ("gemini", "google_genai")):
        if model.startswith(prefix):
            return provider
    return settings.model_provider


@dataclass
class ModelSummary:
    model: str
    passed: int
    total: int
    cost: Optional[float]  # None when the model has no price in app/agent/usage.py
    tokens: int
    seconds: float
    errors: int  # scenarios cut short by an API error (wrong model name, quota, ...)


def run_model(model: str, provider: str, effort: str, scenarios: list[dict],
              report: Path) -> ModelSummary:
    settings.model_name, settings.model_provider, settings.model_effort = model, provider, effort
    from app.agent.graph import ClinicAgent, make_model

    agent = ClinicAgent(make_model(), model_name=model)
    print(f"Running {len(scenarios)} scenarios with {provider}:{model} (effort {effort})\n")
    started = time.perf_counter()
    results = []
    for scenario in scenarios:
        result = run_scenario(agent, scenario)
        for attempt in range(RATE_LIMIT_RETRIES):
            if not (result.error and RATE_LIMITED.search(result.error)):
                break
            if DAILY_QUOTA.search(result.error):
                break
            # A free tier's requests-per-minute cap: wait it out and replay the whole scenario
            # (fresh database and session), so a half-finished turn isn't counted twice.
            print(f"   ... {scenario['id']}: rate limited, retrying in {RATE_LIMIT_WAIT}s")
            time.sleep(RATE_LIMIT_WAIT)
            result = run_scenario(agent, scenario)
        print_result(result)
        results.append(result)
        if result.error and DAILY_QUOTA.search(result.error):
            print(f"\n   Daily quota for {model} is used up: stopping this model after "
                  f"{len(results)} of {len(scenarios)} scenarios.")
            break
    seconds = time.perf_counter() - started

    passed = sum(r.passed for r in results)
    cost_known = all(r.cost_known for r in results)
    cost = sum(r.cost for r in results) if cost_known else None
    write_report(report, results, model, effort, seconds)
    print(f"\nPassed {passed}/{len(results)} ({passed / len(results):.0%})   cost "
          f"{f'${cost:.4f}' if cost is not None else 'unknown (no price in app/agent/usage.py)'}"
          f"   {seconds:.0f}s")
    print(f"Report: {_relative(report)}\n")
    return ModelSummary(model, passed, len(results), cost,
                        sum(r.tokens for r in results), seconds,
                        sum(r.error is not None for r in results))


def write_comparison(path: Path, summaries: list[ModelSummary], effort: str) -> None:
    """One row per model, best pass rate first, then cheapest."""
    ranked = sorted(summaries, key=lambda m: (-m.passed / m.total,
                                              m.cost if m.cost is not None else float("inf")))
    lines = [
        "# Model comparison",
        "",
        f"- Run: {datetime.now():%Y-%m-%d %H:%M}, effort `{effort}` (Anthropic only), "
        f"{ranked[0].total} scenarios from `evals/scenarios.json`",
        "- Cost: paid-tier list prices from `PRICES` in `app/agent/usage.py`. Models with a free "
        "tier cost $0 within its limits.",
        "",
        "| Model | Passed | API errors | Cost (all scenarios) | Cost per scenario | Tokens | Time "
        "| Report |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for m in ranked:
        cost = f"${m.cost:.4f}" if m.cost is not None else "?"
        per = f"${m.cost / m.total:.5f}" if m.cost is not None else "?"
        lines.append(f"| `{m.model}` | {m.passed}/{m.total} ({m.passed / m.total:.0%}) "
                     f"| {m.errors or ''} | {cost} "
                     f"| {per} | {m.tokens:,} | {m.seconds:.0f}s | [{m.model}.md]({m.model}.md) |")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _relative(path: Path) -> Path:
    return path.relative_to(BASE_DIR) if path.is_relative_to(BASE_DIR) else path


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the agent's scripted scenarios.")
    parser.add_argument("--model", action="append",
                        help="model name; repeat to compare models (default: .env)")
    parser.add_argument("--provider", help="default: from the model name (claude-* -> anthropic, "
                        "gemini-* -> google_genai), else MODEL_PROVIDER in .env")
    parser.add_argument("--effort", default=settings.model_effort, help="Anthropic only")
    parser.add_argument("--only", action="append", default=[],
                        help="run scenarios whose id contains this text (repeatable)")
    parser.add_argument("--scenarios", type=Path, default=SCENARIOS_FILE)
    parser.add_argument("--report", type=Path,
                        help="default: evals/reports/<model>.md (one model only)")
    args = parser.parse_args()
    models = args.model or [settings.model_name]
    if args.report and len(models) > 1:
        sys.exit("--report works with one model; with several, each gets evals/reports/<model>.md")

    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")  # Hebrew in the Windows terminal

    # Before anything opens the database.
    settings.db_path = EVAL_DB

    scenarios = json.loads(args.scenarios.read_text(encoding="utf-8"))["scenarios"]
    if args.only:
        scenarios = [s for s in scenarios if any(text in s["id"] for text in args.only)]
    if not scenarios:
        sys.exit("No scenario matches --only.")

    summaries = [
        run_model(model, args.provider or provider_for(model), args.effort, scenarios,
                  args.report or REPORTS_DIR / f"{model}.md")
        for model in models
    ]
    if len(summaries) > 1:
        comparison = REPORTS_DIR / "comparison.md"
        write_comparison(comparison, summaries, args.effort)
        print(comparison.read_text(encoding="utf-8"))
        print(f"Comparison: {_relative(comparison)}")


if __name__ == "__main__":
    main()
