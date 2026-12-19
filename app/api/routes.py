"""HTTP endpoints."""

import logging
import uuid
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.agent.conversation import handle_message
from app.agent.graph import ClinicAgent, get_agent
from app.db.database import connect
from app.models import ActivityRow, Doctor, ScheduleEntry, SlotStatus, Stats
from app.services import dashboard

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: Optional[str] = Field(
        default=None, max_length=100,
        description="Leave empty to start a new conversation; send it back to continue one.")


class ChatResponse(BaseModel):
    session_id: str
    reply: str


@router.post("/chat")
def chat(request: ChatRequest, agent: ClinicAgent = Depends(get_agent)) -> ChatResponse:
    """Send one patient message to the agent and get its reply.

    Every message is saved as an interaction (the dashboard's "requests"), and every action
    the agent runs while answering it is linked to that interaction in action_log.
    """
    session_id = request.session_id or uuid.uuid4().hex
    try:
        _, reply = handle_message(agent, session_id, request.message)
    except Exception:
        # Whatever the provider: no key, a bad key, no credits, a timeout, the service down.
        # The details go to the server log; the patient gets a polite message.
        logger.exception("The agent failed to answer (session %s)", session_id)
        raise HTTPException(503, "The assistant is unavailable right now. Please try again.")
    return ChatResponse(session_id=session_id, reply=reply)


@router.get("/stats")
def stats() -> Stats:
    """The dashboard's metrics: requests, completed / failed / needs-info actions."""
    return dashboard.get_stats()


@router.get("/activity")
def activity(limit: int = Query(default=50, ge=1, le=500)) -> list[ActivityRow]:
    """The newest patient messages first, each with the actions the agent ran for it."""
    return dashboard.get_activity(limit)


@router.get("/doctors")
def doctors() -> list[Doctor]:
    """The clinic's doctors."""
    return dashboard.get_doctors()


@router.get("/schedule")
def schedule(
    day: Optional[date] = Query(default=None, alias="date",
                                description="Only this day (YYYY-MM-DD). Empty = every day."),
    doctor_id: Optional[int] = Query(default=None, description="Only this doctor."),
    status: Optional[SlotStatus] = Query(default=None, description="free or booked."),
) -> list[ScheduleEntry]:
    """The clinic's calendar: every slot, who it's booked for, by time then doctor."""
    return dashboard.get_schedule(day, doctor_id, status)


@router.get("/health")
def health() -> dict:
    """Is the app up and is the database seeded?"""
    conn = connect()
    try:
        counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("doctors", "patients", "schedule")
        }
        booked = conn.execute(
            "SELECT COUNT(*) FROM schedule WHERE status = 'booked'").fetchone()[0]
    finally:
        conn.close()
    return {"status": "ok", **counts, "booked_slots": booked}
