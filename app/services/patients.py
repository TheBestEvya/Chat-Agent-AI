"""Patients: phone number rules and finding or registering a patient."""

import re
import sqlite3
from typing import Optional

from app.db import repository as repo

# Israeli mobile numbers only: 10 digits starting with 05, e.g. 0501234567.
PHONE_PATTERN = re.compile(r"^05\d{8}$")


def normalize_phone(raw: str) -> Optional[str]:
    """'050-111 1111' or '+972 50 1111111' -> '0501111111'. None unless the result is
    a mobile number: 10 digits starting with 05."""
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("972"):
        digits = "0" + digits[3:]
    return digits if PHONE_PATTERN.match(digits) else None


def find_or_create(conn: sqlite3.Connection, full_name: str, phone: str) -> sqlite3.Row:
    """The patient with this phone number; registered first if the number is new.
    An existing patient keeps the name on file (the phone number is what identifies them)."""
    patient = repo.get_patient_by_phone(conn, phone)
    if patient is None:
        repo.create_patient(conn, full_name, phone)
        patient = repo.get_patient_by_phone(conn, phone)
        if patient is None:
            raise RuntimeError(f"Patient {phone} was created but can't be read back")
    return patient
