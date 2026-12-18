"""/api/stats and /api/activity: what the admin page shows after the agent acts."""

import pytest
from fastapi.testclient import TestClient

from app.agent import tools
from app.clock import utc_now_iso
from app.db.database import transaction
from app.main import app
from app.services.action_log import current_interaction_id
from app.services.dashboard import describe
from tests.conftest import first_free_time

COHEN = "Dr. Noa Cohen"


@pytest.fixture
def client(demo):
    with TestClient(app) as client:
        yield client


def as_message(text: str, *tool_calls) -> None:
    """Run tool calls as if the agent made them while answering this patient message."""
    with transaction() as conn:
        interaction_id = conn.execute(
            "INSERT INTO interactions (session_id, message, reply, created_at) "
            "VALUES ('s1', ?, 'ok', ?)", (text, utc_now_iso())).lastrowid
    token = current_interaction_id.set(interaction_id)
    try:
        for tool, args in tool_calls:
            tool.invoke(args)
    finally:
        current_interaction_id.reset(token)


def test_empty_dashboard(client):
    assert client.get("/api/stats").json() == {
        "requests": 0, "completed_actions": 0, "failed_actions": 0, "needs_info_actions": 0}
    assert client.get("/api/activity").json() == []


def test_stats_count_requests_and_actions_by_status(client, demo):
    free = first_free_time(COHEN, demo.next_day)
    as_message("When is Cohen free, and book me",
               (tools.check_availability, {"date": demo.next_day.isoformat()}),       # success
               (tools.schedule_appointment, {"patient_name": "Noam Test", "phone": "0507777777",
                                             "doctor_name": "Cohen", "start_time": free}))  # success
    as_message("Book Dana's slot", (tools.schedule_appointment, {
        "patient_name": "Noam Test", "phone": "0507777777", "doctor_name": "Cohen",
        "start_time": f"{demo.next_day.isoformat()}T10:00"}))                       # failed
    as_message("Book me", (tools.schedule_appointment, {"doctor_name": "Cohen"}))  # needs_info
    as_message("Hi")                                                                # no action

    assert client.get("/api/stats").json() == {
        "requests": 4, "completed_actions": 2, "failed_actions": 1, "needs_info_actions": 1}


def test_activity_rows_are_newest_first_with_request_and_details(client, demo):
    free = first_free_time(COHEN, demo.next_day)
    as_message("When is Cohen free?", (tools.check_availability,
                                       {"date": demo.next_day.isoformat(), "doctor_name": "Cohen"}))
    as_message("Book me at that time", (tools.schedule_appointment, {
        "patient_name": "Noam Test", "phone": "0507777777", "doctor_name": "Cohen",
        "start_time": free}))

    rows = client.get("/api/activity").json()

    assert [r["action_type"] for r in rows] == ["schedule_appointment", "check_availability"]
    newest = rows[0]
    assert newest["status"] == "success"
    assert newest["request"] == "Book me at that time"
    assert newest["reply"] == "ok"
    assert newest["details"].startswith("Noam Test · Dr. Noa Cohen · ")
    assert newest["params"]["phone"] == "0507777777"
    assert newest["result"]["appointment"]["start_time"] == free
    assert newest["created_at"].endswith("Z")  # UTC, the browser shows local time


def test_failed_rows_carry_their_reason(client, demo):
    as_message("Book Dana's slot", (tools.schedule_appointment, {
        "patient_name": "Noam Test", "phone": "0507777777", "doctor_name": "Cohen",
        "start_time": f"{demo.next_day.isoformat()}T10:00"}))

    [row] = client.get("/api/activity").json()

    assert (row["status"], row["reason"]) == ("failed", "slot_taken")


def test_activity_limit(client, demo):
    for _ in range(5):
        as_message("check", (tools.check_availability, {"date": demo.next_day.isoformat()}))

    assert len(client.get("/api/activity?limit=2").json()) == 2
    assert client.get("/api/activity?limit=0").status_code == 422


def test_describe_a_reschedule_shows_old_and_new_time():
    result = {"status": "success", "previous_start_time": "2026-12-20T10:00", "appointment": {
        "patient_name": "Dana Levi", "doctor": COHEN, "start_time": "2026-12-20T13:00"}}

    assert describe("re_schedule_request", {}, result) == (
        "Dana Levi · Dr. Noa Cohen · 20/12 10:00 → 20/12 13:00")


def test_describe_an_incomplete_request_shows_what_was_given():
    result = {"status": "needs_info", "reason": "missing_fields"}
    assert describe("schedule_appointment", {"doctor_name": "Cohen"}, result) == "Cohen"
    assert describe("schedule_appointment", {}, result) == "—"


def test_the_pages_are_served(client):
    assert client.get("/").status_code == 200
    assert client.get("/chat.html").status_code == 200
    assert client.get("/admin.html").status_code == 200
