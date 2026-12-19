"""Token usage and cost of one patient message (all the model calls made to answer it).

A message usually takes 2-3 model calls (decide, call a tool, answer). LangChain puts each call's
token counts on the AIMessage it returns (usage_metadata), so the cost of a message is the sum
over the AIMessages of that turn.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import NamedTuple, Optional

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage


class Price(NamedTuple):
    """USD per million tokens."""
    input: float
    output: float
    cache_read: float
    cache_write: float  # 5-minute cache write (1.25x input)


# Claude: from https://platform.claude.com/docs/en/about-claude/pricing (December 2026).
# Haiku 5.5's price is for prompts up to 100k tokens; this agent's prompts stay far below.
# A model not listed here still gets its tokens counted; its cost shows as unknown.
PRICES: dict[str, Price] = {
    "claude-opus-5-5": Price(input=4.00, output=20.00, cache_read=0.20, cache_write=5.00),
    "claude-sonnet-5-5": Price(input=2.00, output=10.00, cache_read=0.10, cache_write=2.50),
    "claude-haiku-5-5": Price(input=0.10, output=0.50, cache_read=0.01, cache_write=0.125),

    # Gemini, paid tier, prompts up to 200k tokens, from https://aistudio.google.com/docs/pricing
    # (December 2026). Gemini caches repeated prompt prefixes by itself (implicit caching) and
    # charges no extra for writing them, so cache_write is the normal input price. Several of
    # these also have a free tier, where the real cost is $0 within its rate limits.
    "gemini-4-carbon": Price(input=4.00, output=20.00, cache_read=0.20, cache_write=4.00),
    "gemini-4-neon": Price(input=3.00, output=15.00, cache_read=0.15, cache_write=3.00),
    "gemini-4-hydrogen": Price(input=1.50, output=7.50, cache_read=0.075, cache_write=1.50),
    "gemini-helium": Price(input=1.50, output=7.50, cache_read=0.075, cache_write=1.50),
    "gemini-3.1-pro-preview": Price(input=2.00, output=12.00, cache_read=0.20, cache_write=2.00),
    # 3.8 / 3.6 Flash: prices until Dec 31, 2026; from 2027 they double ($1.50 / $7.50).
    "gemini-3.8-flash": Price(input=0.75, output=3.75, cache_read=0.075, cache_write=0.75),
    "gemini-3.6-flash": Price(input=0.75, output=3.75, cache_read=0.075, cache_write=0.75),
    "gemini-3.5-flash-lite": Price(input=0.30, output=2.50, cache_read=0.03, cache_write=0.30),
    "gemini-3.1-flash-lite": Price(input=0.25, output=1.50, cache_read=0.025, cache_write=0.25),
    "gemini-3-flash-preview": Price(input=0.50, output=3.00, cache_read=0.05, cache_write=0.50),
}


@dataclass
class TurnUsage:
    model: str
    input_tokens: int = 0        # every input token, cached or not
    output_tokens: int = 0       # includes thinking
    cache_read_tokens: int = 0   # input tokens served from the prompt cache
    cache_write_tokens: int = 0  # input tokens written to the prompt cache
    model_calls: int = 0

    @property
    def cost_usd(self) -> Optional[float]:
        price = PRICES.get(self.model)
        if price is None:
            return None
        uncached = self.input_tokens - self.cache_read_tokens - self.cache_write_tokens
        return (uncached * price.input + self.cache_read_tokens * price.cache_read
                + self.cache_write_tokens * price.cache_write
                + self.output_tokens * price.output) / 1_000_000


def usage_of_turn(messages: Sequence[BaseMessage], model: str) -> TurnUsage:
    """Add up the model calls since the latest patient message."""
    usage = TurnUsage(model=model)
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            break
        if isinstance(message, AIMessage) and message.usage_metadata:
            meta = message.usage_metadata
            details = meta.get("input_token_details") or {}
            usage.input_tokens += meta.get("input_tokens") or 0
            usage.output_tokens += meta.get("output_tokens") or 0
            usage.cache_read_tokens += details.get("cache_read") or 0
            usage.cache_write_tokens += ((details.get("cache_creation") or 0)
                                         + (details.get("ephemeral_5m_input_tokens") or 0)
                                         + (details.get("ephemeral_1h_input_tokens") or 0))
            usage.model_calls += 1
    return usage
