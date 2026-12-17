"""The graph and /api/chat, with a scripted stand-in for the model (no API calls, no cost).

The scripted model returns pre-written replies in order and records what it was sent, so the
tests check the wiring: tools run, results go back to the model, memory, logging links.
"""

import json

import anthropic
import httpx2  # the HTTP library the anthropic SDK is built on
import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from app.agent.graph import FALLBACK_REPLY, ClinicAgent, get_agent
from app.main import app
from tests.conftest import query


class ScriptedModel(BaseChatModel):
    replies: list = Field(default_factory=list)  # AIMessage, or an exception to raise
    seen: list = Field(default_factory=list)     # the messages sent on each call

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs):
        self.seen.append(list(messages))
        reply = self.replies.pop(0) if self.replies else AIMessage("(no more scripted replies)")
        if isinstance(reply, Exception):
            raise reply
        return ChatResult(generations=[ChatGeneration(message=reply)])


def tool_call(name: str, args: dict, call_id: str = "call_1") -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


@pytest.fixture
def chat(demo):
    """POST to /api/chat with the scripted model; returns (send, model)."""
    model = ScriptedModel()
    agent = ClinicAgent(model)
    app.dependency_overrides[get_agent] = lambda: agent
    with TestClient(app) as client:
        def send(message: str, session_id=None):
            return client.post("/api/chat", json={"message": message, "session_id": session_id})
        yield send, model
    app.dependency_overrides.clear()


def test_tool_runs_and_its_result_goes_back_to_the_model(chat, demo):
    send, model = chat
    model.replies = [
        tool_call("check_availability", {"date": demo.next_day.isoformat(), "doctor_name": "Cohen"}),
        AIMessage("Dr. Cohen is free at 08:30."),
    ]

    response = send("When is Dr. Cohen free?")

    assert response.status_code == 200
    assert response.json()["reply"] == "Dr. Cohen is free at 08:30."
    tool_message = model.seen[1][-1]  # the 2nd model call ends with the tool result
    assert isinstance(tool_message, ToolMessage)
    assert json.loads(tool_message.text)["status"] == "success"


def test_message_and_actions_are_recorded_and_linked(chat, demo):
    send, model = chat
    model.replies = [
        tool_call("check_availability", {"date": demo.next_day.isoformat()}),
        AIMessage("Here are the free times."),
    ]

    send("What's free?")

    [interaction] = query("SELECT * FROM interactions")
    assert (interaction["message"], interaction["reply"]) == ("What's free?",
                                                              "Here are the free times.")
    [action] = query("SELECT * FROM action_log")
    assert action["interaction_id"] == interaction["id"]  # links survive the graph's threads


def test_the_same_session_remembers_the_conversation(chat):
    send, model = chat
    model.replies = [AIMessage("What is your phone number?"), AIMessage("Thanks!"),
                     AIMessage("Hello, stranger.")]

    session_id = send("I want to book Dr. Cohen").json()["session_id"]
    send("050-1234567", session_id)
    send("Hi", None)  # a new conversation

    second_call = [m.content for m in model.seen[1] if not isinstance(m, SystemMessage)]
    assert second_call == ["I want to book Dr. Cohen", "What is your phone number?",
                           "050-1234567"]
    third_call = [m.content for m in model.seen[2] if not isinstance(m, SystemMessage)]
    assert third_call == ["Hi"]


def test_system_prompt_has_todays_date_and_the_doctors(chat):
    send, model = chat
    model.replies = [AIMessage("Hello!")]

    send("Hi")

    system = model.seen[0][0]
    assert isinstance(system, SystemMessage)
    assert "Dr. Noa Cohen (family medicine)" in system.content
    assert "Now, in clinic time" in system.content


def test_an_unknown_tool_is_reported_back_not_crashed(chat):
    send, model = chat
    model.replies = [tool_call("cancel_appointment", {"phone": "0501111111"}),
                     AIMessage("Sorry, I can't cancel here.")]

    response = send("Cancel my appointment")

    assert response.json()["reply"] == "Sorry, I can't cancel here."
    assert json.loads(model.seen[1][-1].text)["reason"] == "unknown_tool"


def test_a_model_stuck_in_a_tool_loop_gets_a_polite_reply(chat, demo):
    send, model = chat
    model.replies = [tool_call("check_availability", {"date": demo.next_day.isoformat()},
                               f"call_{i}") for i in range(20)]

    response = send("Loop forever")

    assert response.status_code == 200
    assert response.json()["reply"] == FALLBACK_REPLY


def test_a_model_outage_returns_503_and_is_recorded(chat):
    send, model = chat
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    model.replies = [anthropic.APIConnectionError(request=request)]

    response = send("Hello?")

    assert response.status_code == 503
    [interaction] = query("SELECT * FROM interactions")
    assert interaction["reply"].startswith("[error")

