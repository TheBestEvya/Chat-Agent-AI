"""The tools the agent can call.

Each tool is a thin layer:
- its docstring tells the model when to use it and what each argument means;
- @logged_action writes the action_log row and turns crashes into an "error" result;
- the service in app/services/ does the actual work and applies the clinic's rules.

Arguments the patient must supply are Optional on purpose: if the model calls a tool before
it has them, the service answers needs_info + missing_fields instead of the model guessing.
"""

from typing import Optional

from langchain_core.tools import tool

from app.services import appointments
from app.services.action_log import logged_action


@tool(parse_docstring=True)
@logged_action("check_availability")
def check_availability(
    date: str, specialty: Optional[str] = None, doctor_name: Optional[str] = None
) -> dict:
    """List the free appointment times on one day, grouped by doctor.

    Use it before booking or rescheduling, and whenever the patient asks when a doctor is free.
    If nothing is free that day, the result includes the nearest free slots as alternatives.

    Args:
        date: The day to check, YYYY-MM-DD.
        specialty: Optional. Only doctors of this specialty, e.g. "family medicine".
        doctor_name: Optional. Only this doctor, in English as in the doctor list,
            e.g. "Dr. Noa Cohen".
    """
    return appointments.check_availability(date, specialty, doctor_name)


@tool(parse_docstring=True)
@logged_action("schedule_appointment")
def schedule_appointment(
    patient_name: Optional[str] = None,
    phone: Optional[str] = None,
    doctor_name: Optional[str] = None,
    start_time: Optional[str] = None,
) -> dict:
    """Book an appointment for a patient.

    Call it as soon as the patient asks to book, even if details are missing: leave them out
    and the result (status "needs_info") lists what to ask for. Only pass details the patient
    actually gave; never invent a name or phone number.
    If the slot is taken, the result includes alternatives to offer.

    Args:
        patient_name: The patient's full name.
        phone: The patient's mobile number: 10 digits starting with 05, e.g. 050-1234567.
            It identifies the patient.
        doctor_name: The doctor, in English as in the doctor list, e.g. "Dr. Noa Cohen".
        start_time: Clinic local time, YYYY-MM-DDTHH:MM, e.g. 2026-12-20T10:00.
    """
    return appointments.schedule_appointment(patient_name, phone, doctor_name, start_time)


@tool(parse_docstring=True)
@logged_action("re_schedule_request")
def re_schedule_request(
    phone: Optional[str] = None,
    current_date: Optional[str] = None,
    new_start_time: Optional[str] = None,
    doctor_name: Optional[str] = None,
) -> dict:
    """Move a patient's existing appointment to a new time, with the same doctor.

    The appointment is found by the patient's phone number and its current date. Call it as
    soon as the patient asks to reschedule, even if details are missing: leave them out and
    the result (status "needs_info") lists what to ask for. Once you have the details, check
    availability before choosing the new time. If the new time can't be booked, the
    appointment stays as it is and the result may include alternatives to offer.

    Args:
        phone: The patient's mobile number: 10 digits starting with 05, e.g. 050-1234567.
        current_date: The date of the existing appointment, YYYY-MM-DD.
        new_start_time: The new time, clinic local, YYYY-MM-DDTHH:MM, e.g. 2026-12-21T11:30.
        doctor_name: Optional, in English as in the doctor list. Only needed if the patient has
            several appointments that day.
    """
    return appointments.re_schedule_request(phone, current_date, new_start_time, doctor_name)


# check_availability is a lookup that supports the two business actions below it.
TOOLS = [check_availability, schedule_appointment, re_schedule_request]
