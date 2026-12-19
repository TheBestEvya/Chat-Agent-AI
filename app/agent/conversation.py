"""Handling one patient message from start to finish. Used by /api/chat and scripts/chat.py."""

from typing import Optional

from app.agent.graph import ClinicAgent
from app.agent.usage import TurnUsage
from app.db import repository as repo
from app.db.database import transaction
from app.services.action_log import current_interaction_id


def handle_message(agent: ClinicAgent, session_id: str, message: str) -> tuple[int, str]:
    """Record the message, let the agent answer it, record the reply.

    While the agent works, current_interaction_id points at this message, so every action
    it runs is logged with a link back to it, and the reply is saved with the tokens and cost
of the model calls. Returns (interaction_id, reply). If the model
    call fails, the failure is recorded as the reply and the error is raised to the caller.
    """
    with transaction() as conn:
        interaction_id = repo.create_interaction(conn, session_id, message)

    token = current_interaction_id.set(interaction_id)
    try:
        reply = agent.reply(session_id, message)
    except Exception as exc:
        _save_reply(interaction_id, f"[error: {type(exc).__name__}]")
        raise
    finally:
        current_interaction_id.reset(token)

    _save_reply(interaction_id, reply.text, reply.usage)
    return interaction_id, reply.text


def _save_reply(interaction_id: int, reply: str, usage: Optional[TurnUsage] = None) -> None:
    with transaction() as conn:
        repo.set_interaction_reply(conn, interaction_id, reply)
        if usage is not None:
            repo.set_interaction_usage(conn, interaction_id, usage)
