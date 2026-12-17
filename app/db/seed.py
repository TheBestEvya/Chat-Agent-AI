"""Create a fresh database: doctors, their slots, and patients with appointments.

Run from the project folder:
    python -m app.db.seed

It deletes the existing database first, so every run starts from the same known state.
Dates are relative to today, so the demo data is never out of date.
"""

import random
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.clock import SLOT_FORMAT, today_local, utc_now_iso
from app.config import settings
from app.db.database import connect, init_db

DAYS_BACK = 7        # past days too, so the clinic has a history (and "that's in the past" can be shown)
DAYS_AHEAD = 14
FILLER_BOOKED_SHARE = 0.3  # share of the remaining slots taken by other patients
WORK_DAYS = {6, 0, 1, 2, 3}  # Sunday to Thursday (Python: Monday = 0 ... Sunday = 6)

# name, specialty, first slot, end of day
DOCTORS = [
    ("Dr. Noa Cohen", "family medicine", time(8, 0), time(14, 0)),
    ("Dr. Avi Levi", "family medicine", time(12, 0), time(18, 0)),
    ("Dr. Maya Mizrahi", "pediatrics", time(8, 0), time(13, 0)),
    ("Dr. Daniel Peretz", "dermatology", time(14, 0), time(19, 0)),
]

# Patients whose appointments set up the demo scenarios (see print_demo_guide).
DEMO_PATIENTS = [
    ("Dana Levi", "0501111111"),
    ("Yossi Ben-David", "0502222222"),
    ("Rina Katz", "0503333333"),
]

FILLER_PATIENTS = [
    ("Moshe Azulay", "0544000001"),
    ("Tamar Friedman", "0544000002"),
    ("Omer Shapiro", "0544000003"),
    ("Shira Goldberg", "0544000004"),
    ("Eitan Biton", "0544000005"),
    ("Michal Avraham", "0544000006"),
]


@dataclass
class DemoDates:
    """The days the demo scenarios were placed on (they move with today's date)."""
    next_day: date       # Dana's appointment
    second_day: date     # Yossi's two appointments
    last_past_day: date  # Rina's appointment, already in the past


def working_days(start: date, end: date) -> list[date]:
    days = []
    day = start
    while day <= end:
        if day.weekday() in WORK_DAYS:
            days.append(day)
        day += timedelta(days=1)
    return days


def insert_doctors(conn: sqlite3.Connection) -> dict[str, int]:
    ids = {}
    for name, specialty, _, _ in DOCTORS:
        cur = conn.execute(
            "INSERT INTO doctors (full_name, specialty) VALUES (?, ?)", (name, specialty)
        )
        ids[name] = cur.lastrowid
    return ids


def insert_slots(conn: sqlite3.Connection, doctor_ids: dict[str, int], days: list[date]) -> int:
    step = timedelta(minutes=settings.slot_minutes)
    now = utc_now_iso()
    rows = []
    for day in days:
        for name, _, day_start, day_end in DOCTORS:
            start = datetime.combine(day, day_start)
            while start + step <= datetime.combine(day, day_end):
                rows.append((doctor_ids[name], start.strftime(SLOT_FORMAT),
                             (start + step).strftime(SLOT_FORMAT), now))
                start += step
    conn.executemany(
        "INSERT INTO schedule (doctor_id, start_time, end_time, updated_at) VALUES (?, ?, ?, ?)",
        rows,
    )
    return len(rows)


def insert_patients(conn: sqlite3.Connection, patients: list[tuple[str, str]]) -> dict[str, int]:
    ids = {}
    for name, phone in patients:
        cur = conn.execute(
            "INSERT INTO patients (full_name, phone, created_at) VALUES (?, ?, ?)",
            (name, phone, utc_now_iso()),
        )
        ids[phone] = cur.lastrowid
    return ids


def book(conn: sqlite3.Connection, doctor_id: int, day: date, at: time, patient_id: int) -> None:
    start = datetime.combine(day, at).strftime(SLOT_FORMAT)
    cur = conn.execute(
        "UPDATE schedule SET status = 'booked', patient_id = ?, updated_at = ? "
        "WHERE doctor_id = ? AND start_time = ? AND status = 'free'",
        (patient_id, utc_now_iso(), doctor_id, start),
    )
    if cur.rowcount != 1:
        raise RuntimeError(f"Seed error: slot {start} of doctor {doctor_id} is missing or taken")


def book_fillers(conn: sqlite3.Connection, filler_ids: list[int]) -> int:
    rng = random.Random(42)  # fixed seed: same "random" bookings on every run
    free_ids = [row["id"] for row in conn.execute(
        "SELECT id FROM schedule WHERE status = 'free' ORDER BY id")]
    chosen = rng.sample(free_ids, int(len(free_ids) * FILLER_BOOKED_SHARE))
    now = utc_now_iso()
    conn.executemany(
        "UPDATE schedule SET status = 'booked', patient_id = ?, updated_at = ? WHERE id = ?",
        [(rng.choice(filler_ids), now, slot_id) for slot_id in chosen],
    )
    return len(chosen)


def seed(verbose: bool = True) -> DemoDates:
    db_file = settings.db_path
    if db_file.exists():
        db_file.unlink()

    today = today_local()
    days = working_days(today - timedelta(days=DAYS_BACK), today + timedelta(days=DAYS_AHEAD))
    past_days = [d for d in days if d < today]
    future_days = [d for d in days if d > today]
    next_day, second_day = future_days[0], future_days[1]
    last_past_day = past_days[-1]

    conn = connect(db_file)
    try:
        init_db(conn)
        with conn:  # one transaction: all or nothing
            doctor = insert_doctors(conn)
            slot_count = insert_slots(conn, doctor, days)
            demo = insert_patients(conn, DEMO_PATIENTS)
            fillers = insert_patients(conn, FILLER_PATIENTS)

            # Scenario appointments are booked BEFORE the random fillers so they always exist.
            book(conn, doctor["Dr. Noa Cohen"], next_day, time(10, 0), demo["0501111111"])
            book(conn, doctor["Dr. Noa Cohen"], second_day, time(9, 0), demo["0502222222"])
            book(conn, doctor["Dr. Daniel Peretz"], second_day, time(15, 0), demo["0502222222"])
            book(conn, doctor["Dr. Avi Levi"], last_past_day, time(13, 0), demo["0503333333"])

            filler_count = book_fillers(conn, list(fillers.values()))
    finally:
        conn.close()

    if verbose:
        print(f"Database created: {db_file}")
        print(f"  {len(DOCTORS)} doctors, {slot_count} slots over {len(days)} working days "
              f"({days[0]} to {days[-1]}), {filler_count} filler bookings")
        print_demo_guide(next_day, second_day, last_past_day)
    return DemoDates(next_day, second_day, last_past_day)


def print_demo_guide(next_day: date, second_day: date, last_past_day: date) -> None:
    fmt = "%a %d/%m"
    print("\nDemo scenarios:")
    print(f"  Dana Levi 0501111111: Dr. Noa Cohen, {next_day:{fmt}} 10:00"
          " -> reschedule it; anyone else booking Dr. Cohen then gets 'slot taken'")
    print(f"  Yossi Ben-David 0502222222: Dr. Cohen 09:00 and Dr. Peretz 15:00 on"
          f" {second_day:{fmt}} -> reschedule without naming the doctor = 'which one?'")
    print(f"  Rina Katz 0503333333: Dr. Avi Levi, {last_past_day:{fmt}} 13:00"
          " (already passed) -> can't be rescheduled")
    print("  A past date -> refused; a Friday/Saturday -> no slots, nearest ones offered")
    print("  A new phone number -> the patient is registered while booking")


if __name__ == "__main__":
    seed()
