"""The model interface the agent loop talks to, and small helpers shared by the providers."""
from __future__ import annotations

import json
import math
from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import Any

from agent.llm.types import ChatMessage, LLMResponse, StreamEvent, ToolSpec

# Separates the stable part of the system prompt (worth caching) from the part that changes now and then.
SPLIT_MARK = "\n\n<!-- end of stable context -->\n\n"


class LLMProvider(ABC):
    name: str = "base"
    model: str = ""
    small_model: str = ""
    context_window: int = 128_000
    max_output_tokens: int = 8_000

    @abstractmethod
    def stream(
        self,
        *,
        system: str,
        messages: list[ChatMessage],
        tools: list[ToolSpec] | None = None,
        max_tokens: int | None = None,
        must_use: tuple[str, ...] = (),
    ) -> Iterator[StreamEvent]:
        """One model call, streamed. The last event is type="done" and carries the LLMResponse. The model may use any
        of `tools` or none; with `must_use` it has to start with one of those named, so it
        can't answer from memory."""

    @abstractmethod
    def complete(
        self, *, system: str, messages: list[ChatMessage], max_tokens: int = 4_000, small: bool = False
    ) -> LLMResponse:
        """A plain call without tools, for side jobs (chat titles, summaries of long chats)."""

    @property
    def configured(self) -> bool:
        return True


def estimate_tokens(text: str) -> int:
    """Cheap, slightly generous token estimate (~3.5 characters per token for English business text)."""
    if not text:
        return 0
    return math.ceil(len(text) / 3.5)


def estimate_blocks_tokens(blocks: list[dict[str, Any]]) -> int:
    total = 0
    for b in blocks:
        t = b.get("type")
        if t == "text":
            total += estimate_tokens(b.get("text", ""))
        elif t == "tool_use":
            total += estimate_tokens(json.dumps(b.get("input", {}), ensure_ascii=False)) + 20
        elif t == "tool_result":
            total += estimate_blocks_tokens(b.get("content", [])) + 10
    return total


def estimate_messages_tokens(messages: list[ChatMessage]) -> int:
    return sum(estimate_blocks_tokens(m.content) + 4 for m in messages)


def parse_tool_arguments(raw: str) -> dict[str, Any]:
    """Parse the model's JSON tool input; never raises (a cut-off or broken input is reported back to the model)."""
    if not raw or not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {"__invalid_json__": raw[:2000]}
    return value if isinstance(value, dict) else {"__invalid_json__": raw[:2000]}
