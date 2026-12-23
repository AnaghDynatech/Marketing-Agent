"""Provider-neutral message / tool / response types (ported from Docupilot's fd_agent/llm/types.py).

Content blocks are plain dicts so they can be stored as JSON:

    {"type": "text", "text": "..."}
    {"type": "tool_use", "id": "...", "name": "...", "input": {...}}
    {"type": "tool_result", "tool_use_id": "...", "content": [text blocks], "is_error": bool}
    {"type": "image", "media_type": "image/jpeg", "data": "<base64>"}  (only in the image reader's call, agent/files.py)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass
class ChatMessage:
    role: Literal["user", "assistant"]
    content: list[dict[str, Any]]
    # The model's own output items, sent back unchanged on the next call (keeps its reasoning between tool calls).
    provider_raw: list | None = None
    provider: str = ""
    model: str = ""


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON schema (type=object)


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0

    def add(self, other: "Usage") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cached_tokens += other.cached_tokens

    def as_dict(self) -> dict[str, int]:
        return {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens, "cached_tokens": self.cached_tokens}


# end_turn | tool_use | max_tokens | refusal
StopReason = str


@dataclass
class LLMResponse:
    content: list[dict[str, Any]]
    stop_reason: StopReason
    usage: Usage = field(default_factory=Usage)
    raw: list | None = None
    model: str = ""
    provider: str = ""

    @property
    def text(self) -> str:
        return "".join(b.get("text", "") for b in self.content if b.get("type") == "text")

    @property
    def tool_uses(self) -> list[dict[str, Any]]:
        return [b for b in self.content if b.get("type") == "tool_use"]


@dataclass
class StreamEvent:
    type: Literal["text", "tool_start", "done"]
    text: str = ""
    tool_id: str = ""
    tool_name: str = ""
    response: LLMResponse | None = None


class LLMError(Exception):
    """A provider or configuration failure that should be shown to the person in plain words."""
