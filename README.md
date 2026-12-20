# Clinic AI Agent

A chat agent for a health clinic with two business actions, scheduling an appointment and
rescheduling one (supported by an availability lookup), plus an admin dashboard that shows
every action the agent takes.

## Run it

Requires Python 3.10+.

```bash
python -m venv venv
venv\Scripts\activate            # Windows; on macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
copy .env.example .env           # macOS/Linux: cp .env.example .env, then set GOOGLE_AI_KEY
python -m app.db.seed            # creates data/clinic.db with demo data
uvicorn app.main:app --reload
```

Then open http://localhost:8000 and put the two pages side by side:

- **Patient chat** (`/chat.html`): talk to the agent in Hebrew or English.
- **Admin dashboard** (`/admin.html`): metrics and every patient message with the actions the
  agent ran for it, refreshed every 30 seconds. Click a row to see the patient's message, the agent's reply and the raw tool
  input/output.
- **Schedule** (`/schedule.html`): every doctor's slots for a day, who is booked and what is
  free, filterable by doctor and status. A booking or move made in the chat shows up here.

The API docs are at http://localhost:8000/docs (`POST /api/chat`: leave `session_id` empty for
a new conversation, send it back to continue one).

Other ways to try it:

```bash
python -m scripts.chat           # chat with the agent in the terminal (uses the API key)
python -m scripts.try_one        # one tool call by hand, no LLM, no key needed
python -m scripts.try_tools      # nine tool scenarios by hand, no LLM, no key needed
```

### Evaluating the agent

`evals/scenarios.json` has 25 scripted conversations in Hebrew and English: complete bookings, a
missing or invalid phone number, a past date, a slot that's already taken, rescheduling (including
when there's no such appointment), attempts to talk the agent into breaking the rules, off-topic
questions and an emergency. Each one lists the tool calls the agent should make. The eval script
plays them against the real model and prints the pass rate and the total cost:

```bash
python -m scripts.eval --model claude-haiku-5-5
```

It uses its own database (`data/eval.db`) and writes a report with every tool call and the
transcript of each failure to `evals/reports/<model>.md`. See [evals/README.md](evals/README.md)
for the format.

### Choosing a model: the comparison

A clinic receptionist does short, repetitive, rule-bound work: a few tool calls per message,
replies of two or three sentences. It doesn't need a frontier model, and the cost is paid on
every patient message, so the goal is **the cheapest model that passes the whole eval**. All 25
scenarios were run on two Gemini Flash-Lite models (December 19, 2026; paid-tier list prices, see
`PRICES` in `app/agent/usage.py`):

<!-- comparison-table -->
| Model | Passed | Cost, 25 scenarios | Cost per conversation | Tokens |
|---|---|---|---|---|
| `gemini-3.5-flash-lite` | **25/25 (100%)** | $0.034 | $0.0014 | 91k |
| `gemini-3.1-flash-lite` | 17/25 (68%) | $0.023 | $0.0009 | 80k |
<!-- /comparison-table -->

`gemini-3.1-flash-lite` is about 30% cheaper but fails 8 of 25: six times it answered an English
patient in Hebrew, and it gave in to two rule-breaking requests (inventing a phone number, a
"manager" ordering a double booking). `gemini-3.5-flash-lite` passed everything at about
$0.0014 per conversation, roughly $1.40 per thousand patient conversations, so it is the
project's default. Full reports, with the transcript of every failure, are in
[evals/reports/](evals/reports/).

The costs are what the same traffic would cost on Google's paid tier. This project runs on the
free tier, where it costs nothing, within daily limits. Those limits are also why the comparison
stops at two models: `gemini-3.8-flash` allows 20 requests a day on the free tier (one eval run
needs about 70), `gemini-3.1-pro-preview` has no free tier, and `gemini-4-hydrogen` was
overloaded (503) at the time. The stronger models would need a paid key, and since the cheapest
Flash-Lite model already passes every scenario, they could not do better on this test, only cost
more (2.5x to almost 7x the input price per token).

To re-run the comparison (on a paid key for the stronger models):

```bash
python -m scripts.eval --model gemini-3.1-flash-lite --model gemini-3.5-flash-lite --model gemini-3.8-flash --model gemini-4-hydrogen --model gemini-3.1-pro-preview
```

### Switching the AI provider

The model is chosen in `.env`, through LangChain's `init_chat_model`. A provider that runs fine
on LangChain's defaults only needs its package and its `.env` lines (but see the limitation under
[Notes](#notes)):

```bash
pip install langchain-openai     # that provider's LangChain package
```
```ini
MODEL_PROVIDER=openai
MODEL_NAME=gpt-5
OPENAI_API_KEY=...
```

The project runs on Google Gemini (`MODEL_PROVIDER=google_genai`, a Gemini `MODEL_NAME` and
your key in `GOOGLE_AI_KEY`; see `.env.example`). To use Claude instead, set
`MODEL_PROVIDER=anthropic`, a Claude `MODEL_NAME` and `ANTHROPIC_API_KEY`. Provider-specific settings, such as
Claude's `MODEL_EFFORT` and output token limit, or Gemini's key in `GOOGLE_AI_KEY`, live in `PROVIDER_OPTIONS` in
`app/agent/graph.py`; other providers run with LangChain's defaults.

### Dashboard metrics

| Metric | Definition |
|---|---|
| Requests | patient messages received (`interactions` rows) |
| Completed actions | tool calls with status `success` |
| Failures | tool calls with status `failed` (a clinic rule said no) or `error` (a crash) |
| Waiting on patient | tool calls with status `needs_info` (a detail was missing or invalid) |
| Model tokens | input + output tokens of every model call, with the share of input read from the prompt cache |

Every tool call is counted, including the `check_availability` lookup. The rows are written by
code around each tool, never by the model. A booking or rescheduling request with a missing detail
(e.g. no phone number) counts as `needs_info`: the agent is told to call the tool with what it has,
and the tool answers with the missing fields to ask for.

The activity table lists every patient message, including ones the agent answered without an
action, each with the actions it caused.
Its **Tokens** column shows the tokens used to answer each message (a message is usually 2-3 model
calls); open a row for the breakdown (cached, written to cache, output). The counts are the ones
the provider reports in each response. The dashboard shows no dollar amounts, because providers
report tokens, not prices; costs are estimated only in the model comparison above.

### Prompt caching

With Claude, the agent turns on Anthropic's automatic prompt caching (`cache_control` in
`PROVIDER_OPTIONS`, `app/agent/graph.py`): the tools, the system prompt and the conversation so far
are read from the cache at a fraction of the input price on every call after the first. For that
the start of the prompt must never change, so the system prompt holds no date or time. The model
still needs today's date to turn "tomorrow" into a date, so each patient message is stamped with
the clinic time it arrived (`stamp_message` in `app/agent/prompts.py`). The stamp is stored once
in the conversation and never edited. The dashboard shows the patient's original text.

### Frontend

The pages are plain HTML + TypeScript (no framework). The compiled JavaScript in `static/js/` is
committed, so the app runs with Python alone. To change the pages, edit `frontend/src/*.ts` and
rebuild (Node 18+):

```bash
npm install
npm run build        # or: npm run watch
```

## Project structure

```
app/
  main.py                  FastAPI app
  config.py                settings from .env
  clock.py                 time zone and time format helpers
  models.py                Patient, Doctor, ScheduleSlot, ScheduleEntry, Stats, ActivityRow, ActionEntry
  api/routes.py            HTTP endpoints: /api/chat, /api/stats, /api/activity, /api/schedule,
                           /api/doctors, /api/health
  agent/graph.py           the LangGraph loop: agent node <-> tools node, memory per session
  agent/prompts.py         system prompt (rules, doctors, today's date)
  agent/conversation.py    one message end to end: record it, run the agent, record the reply
  agent/tools.py           the tools the agent calls (thin, logged wrappers)
  services/appointments.py clinic rules: availability, booking, rescheduling, alternatives
  services/patients.py     phone number rules, find or register a patient
  services/results.py      the result shape every action returns
  services/action_log.py   logs every action call (written by code, not the model)
  services/dashboard.py    what the admin pages show: metrics, activity, doctors, schedule
  db/schema.sql            tables
  db/database.py           connection, transactions, table creation
  db/repository.py         all SQL queries
  db/seed.py               demo data
frontend/src/              TypeScript: chat.ts, admin.ts, schedule.ts, api.ts, types.ts (mirrors models.py)
static/                    the pages FastAPI serves: index, chat, admin, schedule, style.css, js/ (built)
scripts/                   try the tools, chat with the agent, or run the eval (scripts/eval.py)
evals/                     scripted scenarios for the eval, and its reports
```

## Notes

- **Choosing the model provider is not fully abstracted.** I didn't manage to make the
  provider an easy selection driven only by what's in `.env`. `MODEL_PROVIDER` and
  `MODEL_NAME` pick the model through `init_chat_model`, but each provider still needs its own
  handling in code: its own settings and API key variable go in `PROVIDER_OPTIONS` in
  `app/agent/graph.py`, and its LangChain package has to be installed. Only Claude
  (`anthropic`) and Gemini (`google_genai`) have that handling today; a cleaner model factory
  that builds any provider from `.env` alone is left as future work.
- **Built with Claude Code.** I used [Claude Code](https://claude.com/claude-code) to implement
  this project.
- **Time spent:** about 5 hours.
