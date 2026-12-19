"""All SQL for the clinic lives here.

Functions take an open connection and return rows or simple values. They hold no business
rules: deciding whether something is allowed is the job of app/services/.
"""

import sqlite3
from collections.abc import Sequence
from typing import TYPE_CHECKING, Optional

from app.clock import utc_now_iso

if TYPE_CHECKING:
    from app.agent.usage import TurnUsage

Row = sqlite3.Row

# Slot rows always come with their doctor's name and specialty.
SLOT_SELECT = """
    SELECT s.id, s.doctor_id, s.start_time, s.end_time, s.status, s.patient_id,
           d.full_name AS doctor, d.specialty
    FROM schedule s JOIN doctors d ON d.id = s.doctor_id
"""


def _placeholders(values: Sequence) -> str:
    return ", ".join("?" for _ in values)


def _inserted_id(cur: sqlite3.Cursor) -> int:
    """The id of the row the cursor just inserted (always set after an INSERT)."""
    if cur.lastrowid is None:
        raise RuntimeError("INSERT did not return a row id")
    return cur.lastrowid


# ---------- Doctors ----------

def list_doctors(conn: sqlite3.Connection) -> list[Row]:
    return conn.execute("SELECT id, full_name, specialty FROM doctors ORDER BY id").fetchall()


def get_doctor(conn: sqlite3.Connection, doctor_id: int) -> Row:
    return conn.execute(
        "SELECT id, full_name, specialty FROM doctors WHERE id = ?", (doctor_id,)).fetchone()


# ---------- Schedule ----------

def free_slots_between(
    conn: sqlite3.Connection, doctor_ids: Sequence[int], start: str, end: str
) -> list[Row]:
    """Free slots of these doctors starting in [start, end), by doctor, then time."""
    return conn.execute(
        SLOT_SELECT
        + f"WHERE s.status = 'free' AND s.doctor_id IN ({_placeholders(doctor_ids)}) "
        "AND s.start_time >= ? AND s.start_time < ? "
        "ORDER BY d.id, s.start_time",
        (*doctor_ids, start, end),
    ).fetchall()


def nearest_free_slots(
    conn: sqlite3.Connection, doctor_ids: Sequence[int], target: str, not_before: str, limit: int
) -> list[Row]:
    """The `limit` free slots closest in time to `target` (before or after it),
    never starting before `not_before`."""
    return conn.execute(
        SLOT_SELECT
        + f"WHERE s.status = 'free' AND s.doctor_id IN ({_placeholders(doctor_ids)}) "
        "AND s.start_time >= ? "
        "ORDER BY ABS(julianday(s.start_time) - julianday(?)), s.start_time "
        "LIMIT ?",
        (*doctor_ids, not_before, target, limit),
    ).fetchall()


def find_slot(conn: sqlite3.Connection, doctor_id: int, start_time: str) -> Optional[Row]:
    return conn.execute(
        SLOT_SELECT + "WHERE s.doctor_id = ? AND s.start_time = ?", (doctor_id, start_time)
    ).fetchone()


def patient_booking_at(conn: sqlite3.Connection, patient_id: int, start_time: str) -> Optional[Row]:
    """The patient's appointment (with any doctor) starting at this time, if there is one."""
    return conn.execute(
        SLOT_SELECT + "WHERE s.patient_id = ? AND s.start_time = ? AND s.status = 'booked'",
        (patient_id, start_time),
    ).fetchone()


def patient_bookings_between(
    conn: sqlite3.Connection, patient_id: int, start: str, end: str
) -> list[Row]:
    """The patient's appointments starting in [start, end), by time."""
    return conn.execute(
        SLOT_SELECT + "WHERE s.patient_id = ? AND s.status = 'booked' "
        "AND s.start_time >= ? AND s.start_time < ? ORDER BY s.start_time",
        (patient_id, start, end),
    ).fetchall()


def release_slot(conn: sqlite3.Connection, slot_id: int, patient_id: int) -> bool:
    """Free the slot, but only if it is still this patient's booking."""
    cur = conn.execute(
        "UPDATE schedule SET status = 'free', patient_id = NULL, updated_at = ? "
        "WHERE id = ? AND status = 'booked' AND patient_id = ?",
        (utc_now_iso(), slot_id, patient_id),
    )
    return cur.rowcount == 1


def claim_slot(conn: sqlite3.Connection, slot_id: int, patient_id: int) -> bool:
    """Book the slot only if it is still free. Returns False if someone else got it first.
    The check and the update are one statement, so two bookings can never both succeed."""
    cur = conn.execute(
        "UPDATE schedule SET status = 'booked', patient_id = ?, updated_at = ? "
        "WHERE id = ? AND status = 'free'",
        (patient_id, utc_now_iso(), slot_id),
    )
    return cur.rowcount == 1


# ---------- Patients ----------

def get_patient_by_phone(conn: sqlite3.Connection, phone: str) -> Optional[Row]:
    return conn.execute(
        "SELECT id, full_name, phone, created_at FROM patients WHERE phone = ?", (phone,)
    ).fetchone()


def create_patient(conn: sqlite3.Connection, full_name: str, phone: str) -> int:
    cur = conn.execute(
        "INSERT INTO patients (full_name, phone, created_at) VALUES (?, ?, ?)",
        (full_name, phone, utc_now_iso()),
    )
    return _inserted_id(cur)


# ---------- Interactions (one row per chat message) ----------

def create_interaction(conn: sqlite3.Connection, session_id: str, message: str) -> int:
    cur = conn.execute(
        "INSERT INTO interactions (session_id, message, created_at) VALUES (?, ?, ?)",
        (session_id, message, utc_now_iso()),
    )
    return _inserted_id(cur)


def set_interaction_reply(conn: sqlite3.Connection, interaction_id: int, reply: str) -> None:
    conn.execute("UPDATE interactions SET reply = ? WHERE id = ?", (reply, interaction_id))


def set_interaction_usage(conn: sqlite3.Connection, interaction_id: int, usage: "TurnUsage") -> None:
    conn.execute("""
        UPDATE interactions
        SET model = ?, input_tokens = ?, output_tokens = ?, cache_read_tokens = ?,
            cache_write_tokens = ?, cost_usd = ?
        WHERE id = ?
    """, (usage.model, usage.input_tokens, usage.output_tokens, usage.cache_read_tokens,
          usage.cache_write_tokens, usage.cost_usd, interaction_id))


# ---------- Dashboard ----------

def dashboard_counts(conn: sqlite3.Connection) -> Row:
    return conn.execute("""
        SELECT
            (SELECT COUNT(*) FROM interactions)                                  AS requests,
            (SELECT COUNT(*) FROM action_log WHERE status = 'success')           AS completed,
            (SELECT COUNT(*) FROM action_log WHERE status IN ('failed','error')) AS failed,
            (SELECT COUNT(*) FROM action_log WHERE status = 'needs_info')        AS needs_info,
            (SELECT COALESCE(SUM(cost_usd), 0) FROM interactions)                AS cost_usd,
            (SELECT COALESCE(SUM(input_tokens), 0) FROM interactions)            AS input_tokens,
            (SELECT COALESCE(SUM(cache_read_tokens), 0) FROM interactions)       AS cache_read_tokens,
            (SELECT COALESCE(SUM(output_tokens), 0) FROM interactions)           AS output_tokens
    """).fetchone()


def recent_interactions(conn: sqlite3.Connection, limit: int) -> list[Row]:
    """Newest patient messages first, whether or not the agent ran an action for them."""
    return conn.execute("""
        SELECT id, session_id, message, reply, created_at, model, input_tokens, output_tokens,
               cache_read_tokens, cache_write_tokens, cost_usd
        FROM interactions
        ORDER BY id DESC
        LIMIT ?
    """, (limit,)).fetchall()


def actions_for_interactions(conn: sqlite3.Connection, interaction_ids: Sequence[int]) -> list[Row]:
    """The actions run for these messages, in the order they ran."""
    if not interaction_ids:
        return []
    return conn.execute(
        "SELECT id, interaction_id, created_at, action_type, status, params_json, result_json,"
        " duration_ms FROM action_log"
        f" WHERE interaction_id IN ({_placeholders(interaction_ids)}) ORDER BY id",
        tuple(interaction_ids),
    ).fetchall()


def list_schedule(
    conn: sqlite3.Connection,
    day: Optional[str] = None,
    doctor_id: Optional[int] = None,
    status: Optional[str] = None,
) -> list[Row]:
    """Slots with their doctor and patient, by time then doctor. Each filter is optional."""
    return conn.execute("""
        SELECT s.id, s.start_time, s.end_time, s.status,
               d.id AS doctor_id, d.full_name AS doctor, d.specialty,
               p.full_name AS patient_name, p.phone AS patient_phone
        FROM schedule s
        JOIN doctors d ON d.id = s.doctor_id
        LEFT JOIN patients p ON p.id = s.patient_id
        WHERE (:day IS NULL OR date(s.start_time) = :day)
          AND (:doctor_id IS NULL OR s.doctor_id = :doctor_id)
          AND (:status IS NULL OR s.status = :status)
        ORDER BY s.start_time, d.full_name
    """, {"day": day, "doctor_id": doctor_id, "status": status}).fetchall()


# ---------- Action log ----------

def insert_action_log(
    conn: sqlite3.Connection,
    *,
    interaction_id: Optional[int],
    action_type: str,
    status: str,
    params_json: str,
    result_json: str,
    duration_ms: int,
) -> int:
    cur = conn.execute(
        "INSERT INTO action_log (interaction_id, action_type, status, params_json, result_json,"
        " duration_ms, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (interaction_id, action_type, status, params_json, result_json, duration_ms,
         utc_now_iso()),
    )
    return _inserted_id(cur)
