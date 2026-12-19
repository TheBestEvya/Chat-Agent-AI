"""Appointment rules: what is free, what can be booked or moved, and what to offer instead.
No LLM here.

Every public function returns a result dict (see results.py), refusals included. Only a real
bug raises; the tools' logging wrapper turns that into an "error" result.
"""

import sqlite3
from datetime import date, datetime, timedelta
from typing import Optional

from app.clock import CLINIC_TZ, SLOT_FORMAT, now_local, today_local
from app.db import repository as repo
from app.db.database import transaction
from app.services import patients
from app.services.results import ActionRefused, Failed, NeedsInfo, success

ALTERNATIVES_COUNT = 3


# ---------- Actions ----------

def check_availability(
    date: Optional[str], specialty: Optional[str] = None, doctor_name: Optional[str] = None
) -> dict:
    """Free times on one day, grouped by doctor. Filter by doctor or specialty (or neither).
    If nothing is free that day, the nearest free slots are offered as alternatives."""
    try:
        [date_text] = _require(date=date)
        day = _parse_day(date_text)
        if day < today_local():
            raise Failed("date_in_past", f"{day.isoformat()} has already passed. {_today_note()}")

        with transaction() as conn:
            doctors = _pick_doctors(conn, doctor_name, specialty)
            doctor_ids = [d["id"] for d in doctors]
            day_start = f"{day.isoformat()}T00:00"
            next_day_start = f"{(day + timedelta(days=1)).isoformat()}T00:00"
            from_time = max(day_start, _now())  # today: only times that haven't started yet
            rows = repo.free_slots_between(conn, doctor_ids, from_time, next_day_start)

            result = success(date=day.isoformat(), doctors=_group_by_doctor(rows))
            if not rows:
                result["message"] = "Nothing is free on that day; offer the alternatives."
                result["alternatives"] = [
                    _slot_info(r) for r in repo.nearest_free_slots(
                        conn, doctor_ids, day_start, _now(), ALTERNATIVES_COUNT)]
            return result
    except ActionRefused as refusal:
        return refusal.result


def schedule_appointment(
    patient_name: Optional[str],
    phone: Optional[str],
    doctor_name: Optional[str],
    start_time: Optional[str],
) -> dict:
    """Book one slot for a patient (registering them if their phone number is new)."""
    try:
        name, phone_text, doctor_text, start_text = _require(
            patient_name=patient_name, phone=phone, doctor_name=doctor_name,
            start_time=start_time)
        if len(name) < 2:
            raise NeedsInfo("invalid_name", "Ask for the patient's full name.")
        if len(name.split()) < 2:
            raise NeedsInfo("missing_last_name",
                            "Ask the patient for their last name too (first and last name).")
        normalized_phone = _valid_phone(phone_text)
        slot_time = _future_slot_time(start_text, field="start_time")

        # One transaction: if any check below fails, a newly registered patient is rolled back too.
        with transaction() as conn:
            doctor = _pick_one_doctor(conn, doctor_text)
            slot = _bookable_slot(conn, doctor, slot_time)
            patient = patients.find_or_create(conn, name, normalized_phone)
            _refuse_if_patient_busy(conn, patient, slot_time)

            if not repo.claim_slot(conn, slot["id"], patient["id"]):
                raise _slot_taken(conn, doctor, slot_time)  # someone booked it a moment ago

            result = success(appointment=_appointment_info(patient, slot))
            if patient["full_name"] != name:
                result["note"] = (f"This phone number is registered to {patient['full_name']}; "
                                  "the appointment was booked under that name.")
            return result
    except ActionRefused as refusal:
        return refusal.result


def re_schedule_request(
    phone: Optional[str],
    current_date: Optional[str],
    new_start_time: Optional[str],
    doctor_name: Optional[str] = None,
) -> dict:
    """Move a patient's upcoming appointment to a new time with the same doctor.

    The appointment is found by phone + its date (+ doctor, if the patient has several that
    day). The new slot is claimed and the old one freed in ONE transaction: the patient never
    ends up with no appointment, or with two.
    """
    try:
        phone_text, current_text, new_text = _require(
            phone=phone, current_date=current_date, new_start_time=new_start_time)
        normalized_phone = _valid_phone(phone_text)
        current_day = _parse_day(current_text)
        new_time = _future_slot_time(new_text, field="new_start_time")

        with transaction() as conn:
            patient, current = _find_appointment(conn, normalized_phone, current_day, doctor_name)
            if current["start_time"] <= _now():
                raise Failed("appointment_in_past",
                             f"The appointment on {current['start_time']} has already passed.")
            if new_time == current["start_time"]:
                raise Failed("same_time", "The appointment is already at that time.")

            doctor = repo.get_doctor(conn, current["doctor_id"])
            new_slot = _bookable_slot(conn, doctor, new_time)
            _refuse_if_patient_busy(conn, patient, new_time)

            # Claim the new slot first: if that fails, nothing has changed yet.
            if not repo.claim_slot(conn, new_slot["id"], patient["id"]):
                raise _slot_taken(conn, doctor, new_time)
            if not repo.release_slot(conn, current["id"], patient["id"]):
                # Can't happen while nothing else changes appointments; if it ever does, the
                # crash rolls back the claim above, so the patient keeps their original slot.
                raise RuntimeError(f"Could not free slot {current['id']} while rescheduling")

            return success(appointment=_appointment_info(patient, new_slot),
                           previous_start_time=current["start_time"])
    except ActionRefused as refusal:
        return refusal.result


# ---------- Input checks ----------

def _require(**fields: Optional[str]) -> list[str]:
    """Every field must be given and non-blank. Returns their values, stripped, in order;
    otherwise asks for ALL the missing ones at once."""
    missing = [name for name, value in fields.items() if value is None or not value.strip()]
    if missing:
        raise NeedsInfo("missing_fields", f"Ask the patient for: {', '.join(missing)}.",
                        missing_fields=missing)
    return [value.strip() for value in fields.values() if value is not None]


def _parse_day(value: str) -> date:
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        raise NeedsInfo("invalid_date", "date must look like 2026-12-20.") from None


def _valid_phone(text: str) -> str:
    normalized = patients.normalize_phone(text)
    if normalized is None:
        raise NeedsInfo("invalid_phone",
                        "That phone number isn't valid: it must be a 10-digit mobile number "
                        "starting with 05 (e.g. 050-1234567). Ask for it again.")
    return normalized


def _parse_start(value: str, field: str) -> datetime:
    """'2026-12-20T10:00' (clinic time) -> datetime. A time zone, if given, is converted."""
    if len(value) <= 10:  # a date with no time, e.g. "2026-12-20"
        raise NeedsInfo("missing_fields", "Ask the patient what time they want.",
                        missing_fields=[field])
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise NeedsInfo(f"invalid_{field}",
                        f"{field} must look like 2026-12-20T10:00 (clinic time).") from None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(CLINIC_TZ).replace(tzinfo=None)
    return parsed.replace(second=0, microsecond=0)


def _future_slot_time(value: str, field: str) -> str:
    """Parse a requested time, refuse it if it has passed, return it in slot format."""
    start = _parse_start(value, field)
    if start <= now_local():
        raise Failed("time_in_past", f"{start:%Y-%m-%d %H:%M} has already passed. {_today_note()}")
    return start.strftime(SLOT_FORMAT)


# ---------- Slots and appointments ----------

def _bookable_slot(conn: sqlite3.Connection, doctor: sqlite3.Row, slot_time: str) -> sqlite3.Row:
    """The doctor's slot at that time, if it exists and is free; otherwise refuse with alternatives."""
    slot = repo.find_slot(conn, doctor["id"], slot_time)
    if slot is None:
        raise Failed(
            "no_such_slot",
            f"{doctor['full_name']} has no appointment starting at {slot_time} "
            "(outside working hours, or not on a 30-minute mark). Offer the alternatives.",
            alternatives=_alternatives(conn, doctor, slot_time))
    if slot["status"] != "free":
        raise _slot_taken(conn, doctor, slot_time)
    return slot


def _refuse_if_patient_busy(conn: sqlite3.Connection, patient: sqlite3.Row, slot_time: str) -> None:
    clash = repo.patient_booking_at(conn, patient["id"], slot_time)
    if clash is not None:
        raise Failed("patient_already_booked",
                     f"{patient['full_name']} already has an appointment at that time "
                     f"with {clash['doctor']}.")


def _find_appointment(
    conn: sqlite3.Connection, phone: str, day: date, doctor_name: Optional[str]
) -> tuple[sqlite3.Row, sqlite3.Row]:
    """(patient, appointment): the one appointment of this phone number's patient on that
    day, narrowed down by doctor if they named one."""
    # Same answer for "unknown phone" and "no appointment that day": never reveal whether a
    # phone number belongs to a patient of the clinic.
    not_found = Failed("appointment_not_found",
                       "No appointment was found for that phone number on that date. "
                       "Check both with the patient.")
    patient = repo.get_patient_by_phone(conn, phone)
    if patient is None:
        raise not_found
    day_start = f"{day.isoformat()}T00:00"
    next_day_start = f"{(day + timedelta(days=1)).isoformat()}T00:00"
    appointments = repo.patient_bookings_between(conn, patient["id"], day_start, next_day_start)
    if doctor_name and doctor_name.strip():
        wanted = _name_words(doctor_name)
        appointments = [a for a in appointments if wanted <= _name_words(a["doctor"])]
    if not appointments:
        raise not_found
    if len(appointments) > 1:
        raise NeedsInfo("ambiguous_appointment",
                        "The patient has several appointments that day; ask which one.",
                        candidates=[_slot_info(a) for a in appointments])
    return patient, appointments[0]


# ---------- Doctors ----------

def _name_words(name: str) -> set[str]:
    """'Dr. Noa Cohen' -> {'noa', 'cohen'}"""
    return {w for w in name.lower().replace(".", " ").split() if w not in {"dr", "doctor"}}


def _pick_doctors(
    conn: sqlite3.Connection, doctor_name: Optional[str], specialty: Optional[str]
) -> list[sqlite3.Row]:
    """The doctors a request is about: one named doctor, a specialty, or everyone."""
    doctors = repo.list_doctors(conn)
    if doctor_name and doctor_name.strip():
        wanted = _name_words(doctor_name)
        matches = [d for d in doctors if wanted and wanted <= _name_words(d["full_name"])]
        if not matches:
            raise Failed("unknown_doctor", f"The clinic has no doctor called '{doctor_name}'.",
                         doctors=[_doctor_info(d) for d in doctors])
        if len(matches) > 1:
            raise NeedsInfo("ambiguous_doctor", "Several doctors match; ask which one.",
                            candidates=[_doctor_info(d) for d in matches])
        return matches
    if specialty and specialty.strip():
        wanted = specialty.strip().lower()
        matches = [d for d in doctors if wanted in d["specialty"].lower()]
        if not matches:
            raise Failed("unknown_specialty", f"The clinic has no '{specialty}' doctor.",
                         specialties=sorted({d["specialty"] for d in doctors}))
        return matches
    return doctors


def _pick_one_doctor(conn: sqlite3.Connection, doctor_name: str) -> sqlite3.Row:
    return _pick_doctors(conn, doctor_name, specialty=None)[0]


# ---------- Alternatives ----------

def _slot_taken(conn: sqlite3.Connection, doctor: sqlite3.Row, slot_time: str) -> Failed:
    return Failed("slot_taken",
                  f"{doctor['full_name']} is already booked at {slot_time}. Offer the alternatives.",
                  alternatives=_alternatives(conn, doctor, slot_time))


def _alternatives(conn: sqlite3.Connection, doctor: sqlite3.Row, around: str) -> list[dict]:
    """Nearest free slots: same doctor first; if not enough, other doctors of the same specialty."""
    rows = repo.nearest_free_slots(conn, [doctor["id"]], around, _now(), ALTERNATIVES_COUNT)
    if len(rows) < ALTERNATIVES_COUNT:
        colleagues = [d["id"] for d in repo.list_doctors(conn)
                      if d["specialty"] == doctor["specialty"] and d["id"] != doctor["id"]]
        if colleagues:
            rows += repo.nearest_free_slots(conn, colleagues, around, _now(),
                                            ALTERNATIVES_COUNT - len(rows))
    return [_slot_info(r) for r in rows]


# ---------- Output shapes ----------

def _today_note() -> str:
    """For a refusal about the past: lets the model notice it got the year wrong and retry."""
    return (f"Today is {now_local():%A %Y-%m-%d}. If the patient gave no year, use the next "
            "time that date comes and call again.")


def _now() -> str:
    return now_local().strftime(SLOT_FORMAT)


def _doctor_info(doctor: sqlite3.Row) -> dict:
    return {"doctor": doctor["full_name"], "specialty": doctor["specialty"]}


def _appointment_info(patient: sqlite3.Row, slot: sqlite3.Row) -> dict:
    return {
        "patient_name": patient["full_name"],
        "phone": patient["phone"],
        "doctor": slot["doctor"],
        "specialty": slot["specialty"],
        "start_time": slot["start_time"],
        "end_time": slot["end_time"],
    }


def _slot_info(slot: sqlite3.Row) -> dict:
    return {"doctor": slot["doctor"], "specialty": slot["specialty"],
            "start_time": slot["start_time"]}


def _group_by_doctor(slots: list[sqlite3.Row]) -> list[dict]:
    """[{"doctor": ..., "specialty": ..., "free_times": ["08:00", "08:30"]}, ...]"""
    grouped: dict[str, dict] = {}
    for slot in slots:
        entry = grouped.setdefault(
            slot["doctor"],
            {"doctor": slot["doctor"], "specialty": slot["specialty"], "free_times": []})
        entry["free_times"].append(slot["start_time"][11:])  # keep just HH:MM
    return list(grouped.values())
