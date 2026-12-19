"""The agent: a small LangGraph loop between the model and the tools.

    START -> agent --(asked for tools?)--> tools -> agent -> ... -> END
                   \\--(plain answer)----------------------------> END

- agent node: sends the system prompt + the conversation to the model. The model either
  answers in words or asks for one or more tool calls.
- tools node: runs each requested tool and adds its result to the conversation.
- The checkpointer stores each conversation under its session id (thread_id), so the next
  message in the same chat continues where it stopped.
"""

import json
import logging
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Optional

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolCall, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, MessagesState, StateGraph

from app.agent.prompts import build_system_prompt, stamp_message
from app.agent.tools import TOOLS
from app.agent.usage import TurnUsage, usage_of_turn
from app.clock import now_local
from app.config import settings
from app.db import repository as repo
from app.db.database import transaction

logger = logging.getLogger(__name__)

TOOLS_BY_NAME = {tool.name: tool for tool in TOOLS}

# Each step (model call or tools run) counts as one; this caps a runaway tool loop.
MAX_STEPS = 16

# Doctor names must reach the tools in English (the clinic's records are in English).
HEBREW_LETTERS = re.compile(r"[\u0590-\u05FF]")

FALLBACK_REPLY = ("Sorry, I couldn't finish that request. Please try again, "
                  "or call the clinic.")


# Settings that only some providers understand. A provider not listed here runs with
# LangChain's defaults for it.
PROVIDER_OPTIONS = {
    "anthropic": lambda: {
        "max_tokens": 16000,
        # Thinking is always on for current Claude models; effort sets how much they think.
        "output_config": {"effort": settings.model_effort},
        # Automatic prompt caching: the API caches everything up to the latest message and
        # moves that point forward as the conversation grows. The next model call (the next
        # tool step or the patient's next message) reads the tools, the system prompt and the
        # conversation so far from the cache instead of paying full price for them.
        "model_kwargs": {"cache_control": {"type": "ephemeral"}},
    },
    # Gemini: our .env names the key GOOGLE_AI_KEY (LangChain would look for GOOGLE_API_KEY).
    "google_genai": lambda: _key_from("GOOGLE_AI_KEY"),
}


def _key_from(variable: str) -> dict[str, str]:
    """Pass the key in this variable, if set; otherwise the provider looks for its own."""
    key = os.environ.get(variable)
    return {"api_key": key} if key else {}


def make_model() -> BaseChatModel:
    """The chat model named by MODEL_PROVIDER and MODEL_NAME in .env.

    Switching provider means changing those two lines, setting that provider's API key
    variable, and installing its LangChain package (e.g. pip install langchain-openai).
    The graph, the tools and the prompt don't change.
    """
    provider = settings.model_provider
    options = PROVIDER_OPTIONS.get(provider, lambda: {})()
    try:
        return init_chat_model(settings.model_name, model_provider=provider, **options)
    except ImportError as error:
        raise RuntimeError(f"MODEL_PROVIDER={provider} needs its LangChain package: {error}") from error


def build_graph(model: BaseChatModel, checkpointer: Optional[BaseCheckpointSaver] = None):
    model_with_tools = model.bind_tools(TOOLS)

    def agent(state: MessagesState) -> dict:
        system = SystemMessage(build_system_prompt(_doctors()))
        response = model_with_tools.invoke([system, *state["messages"]])
        return {"messages": [response]}

    def tools(state: MessagesState) -> dict:
        results = []
        for call in _requested_tool_calls(state):
            output = _run_tool(call["name"], call["args"])
            results.append(ToolMessage(
                content=json.dumps(output, ensure_ascii=False),
                tool_call_id=call["id"], name=call["name"]))
        return {"messages": results}

    def next_step(state: MessagesState) -> str:
        return "tools" if _requested_tool_calls(state) else END

    graph = StateGraph(MessagesState)
    graph.add_node("agent", agent)
    graph.add_node("tools", tools)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", next_step, ["tools", END])  # where next_step may go
    graph.add_edge("tools", "agent")
    return graph.compile(checkpointer=checkpointer or MemorySaver())


@dataclass
class AgentReply:
    text: str
    usage: TurnUsage  # tokens and cost of every model call made for this message


class ClinicAgent:
    """One graph for the whole app; conversations are kept apart by session id."""

    def __init__(self, model: BaseChatModel, checkpointer: Optional[BaseCheckpointSaver] = None,
                 model_name: str = ""):
        self.graph = build_graph(model, checkpointer)
        self.model_name = model_name  # to price the tokens (see app/agent/usage.py)

    def reply(self, session_id: str, message: str) -> AgentReply:
        config: RunnableConfig = {"configurable": {"thread_id": session_id},
                                  "recursion_limit": MAX_STEPS}
        stamped = HumanMessage(stamp_message(message, now_local()))
        try:
            self.graph.invoke({"messages": [stamped]}, config)
            text = None
        except GraphRecursionError:
            logger.warning("Session %s hit the step limit", session_id)
            text = FALLBACK_REPLY
        # Read the saved conversation, not invoke's result, so a turn cut off by the step
        # limit still reports the tokens it used.
        messages = self.graph.get_state(config).values["messages"]
        usage = usage_of_turn(messages, self.model_name)
        return AgentReply(text or messages[-1].text or FALLBACK_REPLY, usage)


@lru_cache(maxsize=1)
def get_agent() -> ClinicAgent:
    """The app's agent, created on first use (so the app starts even without an API key)."""
    return ClinicAgent(make_model(), model_name=settings.model_name)


def _requested_tool_calls(state: MessagesState) -> list[ToolCall]:
    """The tool calls in the model's latest reply (none if the last message isn't the model's)."""
    last = state["messages"][-1]
    return last.tool_calls if isinstance(last, AIMessage) else []


def _run_tool(name: str, args: dict) -> dict:
    tool = TOOLS_BY_NAME.get(name)
    if tool is None:
        return {"ok": False, "status": "error", "reason": "unknown_tool",
                "message": f"There is no tool called {name}."}
    if HEBREW_LETTERS.search(str(args.get("doctor_name") or "")):
        # Refused before the tool runs, so no action is logged: the model just retries in English.
        logger.warning("%s got a Hebrew doctor_name: %r", name, args["doctor_name"])
        return {"ok": False, "status": "error", "reason": "doctor_name_not_english",
                "message": "Pass doctor_name in English, exactly as in the clinic's doctor "
                           "list (e.g. \"Dr. Noa Cohen\"), and call the tool again."}
    try:
        return tool.invoke(args)
    except Exception as exc:  # arguments that don't match the tool's schema
        logger.warning("Bad arguments for %s: %s", name, exc)
        return {"ok": False, "status": "error", "reason": "invalid_arguments",
                "message": f"The arguments didn't match the tool: {exc}"}


def _doctors() -> list[tuple[str, str]]:
    with transaction() as conn:
        return [(d["full_name"], d["specialty"]) for d in repo.list_doctors(conn)]
