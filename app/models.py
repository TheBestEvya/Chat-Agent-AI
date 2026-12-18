"""The clinic's data types. The frontend's TypeScript interfaces (frontend/src/types.ts)
mirror the ones the browser receives."""

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel

SlotStatus = Literal["free", "booked"]
ActionStatus = Literal["success", "failed", "needs_info", "error"]


class Patient(BaseModel):
    id: int
    full_name: str
    phone: str
    created_at: datetime


class Doctor(BaseModel):
    id: int
    full_name: str
    specialty: str


class ScheduleSlot(BaseModel):
    id: int
    doctor_id: int
    start_time: datetime  # clinic-local time
    end_time: datetime
    status: SlotStatus
    patient_id: Optional[int] = None
    updated_at: datetime


# ---------- Admin dashboard ----------

class Stats(BaseModel):
    """The dashboard's metrics. Definitions (also in the README):
    requests = patient messages; completed = actions with status success;
    failed = actions with status failed or error; needs_info = actions waiting on the patient."""
    requests: int
    completed_actions: int
    failed_actions: int
    needs_info_actions: int


class ScheduleEntry(BaseModel):
    """One slot of the clinic's calendar, as the admin's schedule page shows it."""
    id: int
    start_time: str  # clinic-local time, YYYY-MM-DDTHH:MM
    end_time: str
    status: SlotStatus
    doctor_id: int
    doctor: str
    specialty: str
    patient_name: Optional[str]  # None while the slot is free
    patient_phone: Optional[str]


class ActivityRow(BaseModel):
    """One action the agent ran, with the patient message that caused it."""
    id: int
    created_at: datetime  # UTC
    action_type: str
    status: ActionStatus
    reason: Optional[str]  # why it failed / what's missing; None on success
    details: str           # business details in one line: patient · doctor · time
    request: Optional[str]  # the patient's original message
    reply: Optional[str]    # what the agent answered
    params: dict[str, Any]  # what the agent sent to the tool
    result: dict[str, Any]  # what the tool returned
    duration_ms: int
