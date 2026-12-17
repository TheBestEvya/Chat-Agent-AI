"""The clinic's data types. The frontend's TypeScript interfaces mirror these."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel

SlotStatus = Literal["free", "booked"]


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
