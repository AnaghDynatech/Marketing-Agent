"""The result of a tool call."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolOutcome:
    content: list[dict[str, Any]]
    is_error: bool = False
    summary: str = ""  # one short line for the activity row ("Found 6 topics")
    # Things the tool made or changed, shown as cards in the chat and saved with the results ({kind: "post", ...}).
    cards: list[dict[str, Any]] = field(default_factory=list)

    @staticmethod
    def text(text: str, summary: str = "", cards: list[dict[str, Any]] | None = None) -> "ToolOutcome":
        return ToolOutcome(content=[{"type": "text", "text": text}], summary=summary, cards=list(cards or []))

    @staticmethod
    def error(text: str) -> "ToolOutcome":
        return ToolOutcome(content=[{"type": "text", "text": text}], is_error=True, summary=text[:160])
