"""Business rules for check_availability and schedule_appointment (services only, no LLM)."""

from datetime import timedelta

from app.clock import today_local
from app.db import repository
from app.db.database import transaction
from app.services.appointments import check_availability, schedule_appointment
from tests.conftest import count, first_free_time, query, slot

COHEN = "Dr. Noa Cohen"
NEW_PATIENT = {"patient_name": "Noam Test", "phone": "050-777-7777"}


# ---------- check_availability ----------

def test_availability_lists_free_times_and_hides_booked_ones(demo):
    result = check_availability(demo.next_day.isoformat(), doctor_name="Cohen")

    assert result["status"] == "success"
    assert [d["doctor"] for d in result["doctors"]] == [COHEN]
    free_times = result["doctors"][0]["free_times"]
    assert "10:00" not in free_times  # Dana's appointment
    for hhmm in free_times:
        assert slot(COHEN, f"{demo.next_day.isoformat()}T{hhmm}")["status"] == "free"


def test_availability_by_specialty_returns_only_that_specialty(demo):
    result = check_availability(demo.next_day.isoformat(), specialty="family medicine")

    assert result["status"] == "success"
    assert {d["specialty"] for d in result["doctors"]} == {"family medicine"}


def test_availability_on_a_day_off_offers_alternatives(demo):
    friday = today_local() + timedelta(days=1)
    while friday.weekday() != 4:
        friday += timedelta(days=1)

    result = check_availability(friday.isoformat())

    assert result["status"] == "success"
    assert result["doctors"] == []
    assert len(result["alternatives"]) == 3


def test_availability_rejects_a_past_date(demo):
    result = check_availability(demo.last_past_day.isoformat())
    assert (result["status"], result["reason"]) == ("failed", "date_in_past")


def test_availability_unknown_doctor_lists_the_real_doctors(demo):
    result = check_availability(demo.next_day.isoformat(), doctor_name="Dr. House")

    assert (result["status"], result["reason"]) == ("failed", "unknown_doctor")
    assert len(result["doctors"]) == 4


def test_availability_invalid_date_asks_again(demo):
    result = check_availability("next sunday")
    assert (result["status"], result["reason"]) == ("needs_info", "invalid_date")


# ---------- schedule_appointment: happy path ----------

def test_schedule_books_the_slot_and_registers_the_patient(demo):
    start = first_free_time(COHEN, demo.next_day)

    result = schedule_appointment(doctor_name="Cohen", start_time=start, **NEW_PATIENT)

    assert result["status"] == "success"
    assert result["appointment"]["doctor"] == COHEN
    assert result["appointment"]["phone"] == "0507777777"  # normalized
    patient = query("SELECT * FROM patients WHERE phone = '0507777777'")[0]
    booked = slot(COHEN, start)
    assert (booked["status"], booked["patient_id"]) == ("booked", patient["id"])


def test_schedule_existing_phone_keeps_the_name_on_file(demo):
    start = first_free_time(COHEN, demo.second_day)

    result = schedule_appointment("Dana L", "0501111111", "Cohen", start)

    assert result["status"] == "success"
    assert result["appointment"]["patient_name"] == "Dana Levi"
    assert "note" in result


# ---------- schedule_appointment: edge cases ----------

def test_schedule_taken_slot_offers_three_free_alternatives(demo):
    danas_slot = f"{demo.next_day.isoformat()}T10:00"

    result = schedule_appointment(doctor_name="Cohen", start_time=danas_slot, **NEW_PATIENT)

    assert (result["status"], result["reason"]) == ("failed", "slot_taken")
    assert len(result["alternatives"]) == 3
    for alt in result["alternatives"]:
        assert alt["doctor"] == COHEN  # same doctor first
        assert slot(alt["doctor"], alt["start_time"])["status"] == "free"


def test_losing_a_booking_race_rolls_back_the_new_patient(demo, monkeypatch):
    # Simulate another patient grabbing the slot between our "is it free?" check and our update.
    monkeypatch.setattr(repository, "claim_slot", lambda *_args: False)
    start = first_free_time(COHEN, demo.next_day)
    patients_before = count("patients")

    result = schedule_appointment(doctor_name="Cohen", start_time=start, **NEW_PATIENT)

    assert (result["status"], result["reason"]) == ("failed", "slot_taken")
    assert result["alternatives"]
    assert count("patients") == patients_before  # the registration was rolled back too


def test_schedule_missing_details_asks_for_them(demo):
    result = schedule_appointment("Noam Test", None, "Cohen", None)

    assert (result["status"], result["reason"]) == ("needs_info", "missing_fields")
    assert result["missing_fields"] == ["phone", "start_time"]


def test_schedule_first_name_only_asks_for_the_last_name(demo):
    start = first_free_time(COHEN, demo.next_day)
    result = schedule_appointment("Noam", "0507777777", "Cohen", start)

    assert (result["status"], result["reason"]) == ("needs_info", "missing_last_name")
    assert slot(COHEN, start)["status"] == "free"  # nothing was booked
    assert not query("SELECT id FROM patients WHERE phone = '0507777777'")  # nor registered


def test_schedule_invalid_phone_asks_again(demo):
    start = first_free_time(COHEN, demo.next_day)
    result = schedule_appointment("Noam Test", "12345", "Cohen", start)
    assert (result["status"], result["reason"]) == ("needs_info", "invalid_phone")


def test_schedule_in_the_past_is_refused(demo):
    result = schedule_appointment(doctor_name="Levi", start_time=f"{demo.last_past_day}T14:00",
                                  **NEW_PATIENT)
    assert (result["status"], result["reason"]) == ("failed", "time_in_past")


def test_schedule_outside_the_slot_grid_offers_alternatives(demo):
    result = schedule_appointment(doctor_name="Cohen", start_time=f"{demo.next_day}T10:15",
                                  **NEW_PATIENT)

    assert (result["status"], result["reason"]) == ("failed", "no_such_slot")
    assert len(result["alternatives"]) == 3


def test_schedule_patient_cannot_be_in_two_places_at_once(demo):
    # Yossi sees Dr. Cohen at 09:00 on second_day. Make Dr. Mizrahi's 09:00 free, then try it.
    yossis_time = f"{demo.second_day.isoformat()}T09:00"
    with transaction() as conn:
        conn.execute(
            "UPDATE schedule SET status = 'free', patient_id = NULL WHERE start_time = ? "
            "AND doctor_id = (SELECT id FROM doctors WHERE full_name = 'Dr. Maya Mizrahi')",
            (yossis_time,))

    result = schedule_appointment("Yossi Ben-David", "0502222222", "Mizrahi", yossis_time)

    assert (result["status"], result["reason"]) == ("failed", "patient_already_booked")
    assert slot("Dr. Maya Mizrahi", yossis_time)["status"] == "free"


def test_schedule_unknown_doctor_is_refused(demo):
    result = schedule_appointment(doctor_name="Dr. House", start_time=f"{demo.next_day}T10:00",
                                  **NEW_PATIENT)
    assert (result["status"], result["reason"]) == ("failed", "unknown_doctor")
