"""What the admin dashboard shows: the metrics and the activity rows."""

import json
from datetime import date
from typing import Optional

from app.db import repository as repo
from app.db.database import transaction
from app.models import ActivityRow, Doctor, ScheduleEntry, SlotStatus, Stats


def get_stats() -> Stats:
    with transaction() as conn:
        row = repo.dashboard_counts(conn)
    return Stats(requests=row["requests"], completed_actions=row["completed"],
                 failed_actions=row["failed"], needs_info_actions=row["needs_info"])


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
    with transaction() as conn:
        rows = repo.recent_actions(conn, limit)
    activity = []
    for row in rows:
        params = json.loads(row["params_json"] or "{}")
        result = json.loads(row["result_json"] or "{}")
        activity.append(ActivityRow(
            id=row["id"],
            created_at=row["created_at"],
            action_type=row["action_type"],
            status=row["status"],
            reason=result.get("reason"),
            details=describe(row["action_type"], params, result),
            request=row["request"],
            reply=row["reply"],
            params=params,
            result=result,
            duration_ms=row["duration_ms"] or 0,
        ))
    return activity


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
