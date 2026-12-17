"""Business rules for re_schedule_request: move one appointment, never lose or duplicate it."""

import json

from app.agent import tools
from app.db import repository
from app.services.appointments import re_schedule_request, schedule_appointment
from tests.conftest import first_free_time, query, slot

COHEN = "Dr. Noa Cohen"
DANA = "0501111111"
YOSSI = "0502222222"
RINA = "0503333333"


def danas_slot(demo) -> str:
    return f"{demo.next_day.isoformat()}T10:00"


def dana_id() -> int:
    return query("SELECT id FROM patients WHERE phone = ?", DANA)[0]["id"]


# ---------- Happy path ----------

def test_reschedule_moves_the_appointment_and_frees_the_old_slot(demo):
    new_time = first_free_time(COHEN, demo.next_day)

    result = re_schedule_request("050-111-1111", demo.next_day.isoformat(), new_time)

    assert result["status"] == "success"
    assert result["appointment"]["start_time"] == new_time
    assert result["previous_start_time"] == danas_slot(demo)
    assert slot(COHEN, new_time)["patient_id"] == dana_id()
    old = slot(COHEN, danas_slot(demo))
    assert (old["status"], old["patient_id"]) == ("free", None)


def test_reschedule_to_another_day_keeps_the_same_doctor(demo):
    new_time = first_free_time(COHEN, demo.second_day)

    result = re_schedule_request(DANA, demo.next_day.isoformat(), new_time)

    assert result["status"] == "success"
    assert result["appointment"]["doctor"] == COHEN


def test_naming_the_doctor_picks_one_of_several_appointments(demo):
    new_time = first_free_time("Dr. Daniel Peretz", demo.second_day)

    result = re_schedule_request(YOSSI, demo.second_day.isoformat(), new_time, "Peretz")

    assert result["status"] == "success"
    assert result["previous_start_time"] == f"{demo.second_day.isoformat()}T15:00"
    assert slot(COHEN, f"{demo.second_day.isoformat()}T09:00")["status"] == "booked"  # untouched


# ---------- Edge cases ----------

def test_taken_new_slot_keeps_the_original_and_offers_alternatives(demo):
    new_time = first_free_time(COHEN, demo.next_day)
    schedule_appointment("Someone Else", "0509999999", "Cohen", new_time)  # now it's taken

    result = re_schedule_request(DANA, demo.next_day.isoformat(), new_time)

    assert (result["status"], result["reason"]) == ("failed", "slot_taken")
    assert len(result["alternatives"]) == 3
    assert slot(COHEN, danas_slot(demo))["patient_id"] == dana_id()  # Dana keeps her slot


def test_several_appointments_that_day_asks_which_one(demo):
    new_time = first_free_time(COHEN, demo.second_day)

    result = re_schedule_request(YOSSI, demo.second_day.isoformat(), new_time)

    assert (result["status"], result["reason"]) == ("needs_info", "ambiguous_appointment")
    assert {c["doctor"] for c in result["candidates"]} == {COHEN, "Dr. Daniel Peretz"}


def test_unknown_phone_and_wrong_date_get_the_same_answer(demo):
    new_time = first_free_time(COHEN, demo.second_day)

    unknown_phone = re_schedule_request("0508888888", demo.next_day.isoformat(), new_time)
    wrong_date = re_schedule_request(DANA, demo.second_day.isoformat(), new_time)

    # Identical answers: the agent can't be used to find out who is a patient here.
    assert unknown_phone == wrong_date
    assert (unknown_phone["status"], unknown_phone["reason"]) == ("failed",
                                                                  "appointment_not_found")


def test_an_appointment_that_already_happened_cannot_be_moved(demo):
    new_time = first_free_time("Dr. Avi Levi", demo.second_day)

    result = re_schedule_request(RINA, demo.last_past_day.isoformat(), new_time)

    assert (result["status"], result["reason"]) == ("failed", "appointment_in_past")


def test_moving_to_the_same_time_is_refused(demo):
    result = re_schedule_request(DANA, demo.next_day.isoformat(), danas_slot(demo))
    assert (result["status"], result["reason"]) == ("failed", "same_time")


def test_new_time_in_the_past_is_refused(demo):
    result = re_schedule_request(DANA, demo.next_day.isoformat(),
                                 f"{demo.last_past_day.isoformat()}T10:00")
    assert (result["status"], result["reason"]) == ("failed", "time_in_past")


def test_new_time_outside_the_slot_grid_offers_alternatives(demo):
    result = re_schedule_request(DANA, demo.next_day.isoformat(),
                                 f"{demo.next_day.isoformat()}T10:15")

    assert (result["status"], result["reason"]) == ("failed", "no_such_slot")
    assert result["alternatives"]


def test_missing_details_are_asked_for_together(demo):
    result = re_schedule_request(DANA, None, None)

    assert (result["status"], result["reason"]) == ("needs_info", "missing_fields")
    assert result["missing_fields"] == ["current_date", "new_start_time"]


def test_new_date_without_a_time_asks_for_the_time(demo):
    result = re_schedule_request(DANA, demo.next_day.isoformat(), demo.second_day.isoformat())

    assert result["status"] == "needs_info"
    assert result["missing_fields"] == ["new_start_time"]


# ---------- All or nothing ----------

def test_a_crash_halfway_leaves_the_original_appointment_in_place(demo, monkeypatch):
    # The new slot gets claimed, then freeing the old one fails: everything must roll back.
    monkeypatch.setattr(repository, "release_slot", lambda *_args: False)
    new_time = first_free_time(COHEN, demo.next_day)

    result = tools.re_schedule_request.invoke(
        {"phone": DANA, "current_date": demo.next_day.isoformat(), "new_start_time": new_time})

    assert result["status"] == "error"
    assert slot(COHEN, danas_slot(demo))["patient_id"] == dana_id()  # still hers
    assert slot(COHEN, new_time)["status"] == "free"  # the claim was undone


def test_reschedule_tool_call_is_logged(demo):
    new_time = first_free_time(COHEN, demo.next_day)

    tools.re_schedule_request.invoke(
        {"phone": DANA, "current_date": demo.next_day.isoformat(), "new_start_time": new_time})

    row = query("SELECT * FROM action_log ORDER BY id DESC LIMIT 1")[0]
    assert (row["action_type"], row["status"]) == ("re_schedule_request", "success")
    assert json.loads(row["result_json"])["previous_start_time"] == danas_slot(demo)
