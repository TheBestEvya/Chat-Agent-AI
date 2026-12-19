"""Deterministic action logging: every action call writes one action_log row.

The row is written by code, never by the model, so the dashboard shows what really happened:
the exact input, the exact result, its status and how long it took.
"""

import functools
import inspect
import json
import logging
import time
from collections.abc import Callable
from contextvars import ContextVar
from typing import Optional

from app.db import repository as repo
from app.db.database import transaction

logger = logging.getLogger(__name__)

# The chat endpoint sets this for the duration of one user message, so every action the
# agent runs for that message is linked to it. None when actions run outside a chat (scripts).
current_interaction_id: ContextVar[Optional[int]] = ContextVar(
    "current_interaction_id", default=None)

CRASH_RESULT = {
    "ok": False,
    "status": "error",
    "reason": "internal_error",
    "message": "Something went wrong on the clinic's side. Apologise and suggest calling the clinic.",
}


def logged_action(action_type: str) -> Callable:
    """Decorator: run the action, never let it raise, and log the call.

    A crash becomes an "error" result (and a traceback in the server log), so the agent can
    still answer the patient politely.
    """
    def decorator(func: Callable[..., dict]) -> Callable[..., dict]:
        signature = inspect.signature(func)

        @functools.wraps(func)
        def wrapper(*args, **kwargs) -> dict:
            params = dict(signature.bind(*args, **kwargs).arguments)
            started = time.perf_counter()
            try:
                result = func(*args, **kwargs)
            except Exception:
                logger.exception("Action %s crashed with %s", action_type, params)
                result = dict(CRASH_RESULT)
            duration_ms = round((time.perf_counter() - started) * 1000)
            _write_log_row(action_type, params, result, duration_ms)
            return result

        return wrapper

    return decorator


def _write_log_row(action_type: str, params: dict, result: dict, duration_ms: int) -> None:
    # Its own transaction: the row is saved even when the action itself was rolled back.
    try:
        with transaction() as conn:
            repo.insert_action_log(
                conn,
                interaction_id=current_interaction_id.get(),
                action_type=action_type,
                status=result.get("status", "error"),
                params_json=json.dumps(params, ensure_ascii=False),  # keep Hebrew readable
                result_json=json.dumps(result, ensure_ascii=False),
                duration_ms=duration_ms,
            )
    except Exception:
        # A logging failure must not undo a booking the patient was already told about.
        logger.exception("Could not write the action_log row for %s", action_type)
