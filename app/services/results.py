"""The one result shape every action returns to the agent.

    {"ok": True,  "status": "success", ...data}
    {"ok": False, "status": "failed" | "needs_info", "reason": "<code>", "message": "...", ...data}

- success:    the action was done (or the question was answered).
- failed:     a clinic rule says no (slot taken, time in the past...). Data may offer alternatives.
- needs_info: the request is missing or has an invalid detail; the agent should ask the patient.
- error:      an unexpected crash. Only the logging wrapper produces it (app/services/action_log.py).

Inside a service, a refusal is RAISED (Failed / NeedsInfo) rather than returned. That lets
`with transaction()` roll back anything already written, and the service's top level turns the
exception back into a plain result. Tools never raise to the agent.
"""

from typing import Any


def success(**data: Any) -> dict:
    return {"ok": True, "status": "success", **data}


class ActionRefused(Exception):
    status = "failed"

    def __init__(self, reason: str, message: str, **data: Any):
        super().__init__(message)
        self.result = {"ok": False, "status": self.status, "reason": reason,
                       "message": message, **data}


class Failed(ActionRefused):
    status = "failed"


class NeedsInfo(ActionRefused):
    status = "needs_info"
