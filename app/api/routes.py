"""HTTP endpoints."""

import logging
import uuid
from typing import Optional

import anthropic
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.agent.conversation import handle_message
from app.agent.graph import ClinicAgent, get_agent
from app.db.database import connect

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
    except anthropic.APIError:
        logger.exception("The model call failed (session %s)", session_id)
        raise HTTPException(503, "The assistant is unavailable right now. Please try again.")
    return ChatResponse(session_id=session_id, reply=reply)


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
