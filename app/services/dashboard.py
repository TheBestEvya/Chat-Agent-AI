"""What the admin dashboard shows: the metrics and the activity rows."""

import json
from datetime import date
from typing import Optional

from app.db import repository as repo
from app.db.database import transaction
from app.models import ActionEntry, ActivityRow, Doctor, ScheduleEntry, SlotStatus, Stats, Usage


def get_stats() -> Stats:
    with transaction() as conn:
        row = repo.dashboard_counts(conn)
    return Stats(requests=row["requests"], completed_actions=row["completed"],
                 failed_actions=row["failed"], needs_info_actions=row["needs_info"],
                 cost_usd=row["cost_usd"], input_tokens=row["input_tokens"],
                 cache_read_tokens=row["cache_read_tokens"], output_tokens=row["output_tokens"])


def get_doctors() -> list[Doctor]:
    with transaction() as conn:
        return [Doctor(**dict(row)) for row in repo.list_doctors(conn)]


def get_schedule(
    day: Optional[date] = None,
    doctor_id: Optional[int] = None,
    status: Optional[SlotStatus] = None,
) -> list[ScheduleEntry]:
    with transaction() as conn:
        rows = repo.list_schedule(conn, day.isoformat() if day else None, doctor_id, status)
    return [ScheduleEntry(**dict(row)) for row in rows]


def get_activity(limit: int = 50) -> list[ActivityRow]:
    """The newest patient messages, every one of them, each with the actions run for it."""
    with transaction() as conn:
        interactions = repo.recent_interactions(conn, limit)
        action_rows = repo.actions_for_interactions(conn, [i["id"] for i in interactions])

    actions_by_interaction: dict[int, list[ActionEntry]] = {}
    for row in action_rows:
        actions_by_interaction.setdefault(row["interaction_id"], []).append(_action_entry(row))

    return [
        ActivityRow(
            id=row["id"],
            created_at=row["created_at"],
            session_id=row["session_id"],
            request=row["message"],
            reply=row["reply"],
            actions=actions_by_interaction.get(row["id"], []),
            usage=_usage(row),
        )
        for row in interactions
    ]


def _usage(row: repo.Row) -> Optional[Usage]:
    if row["model"] is None:  # no reply saved yet, or the model call failed
        return None
    return Usage(model=row["model"], input_tokens=row["input_tokens"],
                 output_tokens=row["output_tokens"], cache_read_tokens=row["cache_read_tokens"],
                 cache_write_tokens=row["cache_write_tokens"], cost_usd=row["cost_usd"])


def _action_entry(row: repo.Row) -> ActionEntry:
    params = json.loads(row["params_json"] or "{}")
    result = json.loads(row["result_json"] or "{}")
    return ActionEntry(
        id=row["id"],
        created_at=row["created_at"],
        action_type=row["action_type"],
        status=row["status"],
        reason=result.get("reason"),
        details=describe(row["action_type"], params, result),
        params=params,
        result=result,
        duration_ms=row["duration_ms"] or 0,
    )


def describe(action_type: str, params: dict, result: dict) -> str:
    """The business details of one action in a single line, e.g.
    'Dana Levi · Dr. Noa Cohen · 20/12 10:00 → 20/12 13:00'."""
    appointment = result.get("appointment")
    if appointment:  # a successful booking or move: show what is now in the calendar
        when = _when(appointment["start_time"])
        if result.get("previous_start_time"):
            when = f"{_when(result['previous_start_time'])} → {when}"
        return " · ".join([appointment["patient_name"], appointment["doctor"], when])

    if action_type == "check_availability":
        parts = [params.get("doctor_name") or params.get("specialty") or "all doctors",
                 _when(params.get("date"))]
        if result.get("status") == "success":
            free = sum(len(d["free_times"]) for d in result.get("doctors", []))
            parts.append(f"{free} free times")
        return " · ".join(p for p in parts if p)

    # Refused or incomplete: show what was asked for.
    asked = [params.get("patient_name"), params.get("phone"), params.get("doctor_name"),
             _when(params.get("start_time") or params.get("new_start_time"))]
    return " · ".join(p for p in asked if p) or "—"


def _when(value: Optional[str]) -> str:
    """'2026-12-20T10:00' -> '20/12 10:00'; '2026-12-20' -> '20/12'. Anything else as given."""
    if not value:
        return ""
    date_part, _, time_part = value.partition("T")
    pieces = date_part.split("-")
    if len(pieces) != 3:
        return value
    day = f"{pieces[2]}/{pieces[1]}"
    return f"{day} {time_part[:5]}" if time_part else day
