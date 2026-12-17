"""Calling the tools the way the agent will: every call must leave exactly one action_log row."""

import json

from app.agent import tools
from app.clock import utc_now_iso
from app.db.database import transaction
from app.services import appointments
from app.services.action_log import current_interaction_id
from tests.conftest import count, first_free_time, query

COHEN = "Dr. Noa Cohen"


def last_log() -> dict:
    return query("SELECT * FROM action_log ORDER BY id DESC LIMIT 1")[0]


def test_successful_booking_is_logged(demo):
    start = first_free_time(COHEN, demo.next_day)
    args = {"patient_name": "Noam Test", "phone": "0507777777",
            "doctor_name": "Cohen", "start_time": start}

    result = tools.schedule_appointment.invoke(args)

    row = last_log()
    assert result["status"] == "success"
    assert (row["action_type"], row["status"]) == ("schedule_appointment", "success")
    assert json.loads(row["params_json"]) == args
    assert json.loads(row["result_json"]) == result
    assert row["duration_ms"] >= 0


def test_refused_booking_is_logged_as_failed(demo):
    tools.schedule_appointment.invoke({
        "patient_name": "Noam Test", "phone": "0507777777",
        "doctor_name": "Cohen", "start_time": f"{demo.next_day}T10:00"})  # Dana's slot

    row = last_log()
    assert row["status"] == "failed"
    assert json.loads(row["result_json"])["reason"] == "slot_taken"


def test_missing_details_are_logged_as_needs_info(demo):
    tools.schedule_appointment.invoke({"doctor_name": "Cohen"})
    assert last_log()["status"] == "needs_info"


def test_every_tool_call_writes_exactly_one_row(demo):
    tools.check_availability.invoke({"date": demo.next_day.isoformat()})
    tools.check_availability.invoke({"date": "not a date"})
    tools.schedule_appointment.invoke({})

    assert count("action_log") == 3


def test_a_crash_becomes_an_error_result_and_is_logged(demo, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("database on fire")

    monkeypatch.setattr(appointments, "check_availability", broken)

    result = tools.check_availability.invoke({"date": demo.next_day.isoformat()})

    assert (result["status"], result["reason"]) == ("error", "internal_error")
    assert last_log()["status"] == "error"


def test_actions_are_linked_to_the_current_chat_message(demo):
    with transaction() as conn:
        interaction_id = conn.execute(
            "INSERT INTO interactions (session_id, message, created_at) VALUES (?, ?, ?)",
            ("session-1", "When is Dr. Cohen free?", utc_now_iso())).lastrowid

    token = current_interaction_id.set(interaction_id)
    try:
        tools.check_availability.invoke({"date": demo.next_day.isoformat(),
                                         "doctor_name": "Cohen"})
    finally:
        current_interaction_id.reset(token)

    assert last_log()["interaction_id"] == interaction_id
