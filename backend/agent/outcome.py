"""The result of a tool call."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class ToolOutcome:
    content: list[dict[str, Any]]
    is_error: bool = False
    summary: str = ""  # one short line for the activity row ("Found 6 topics")

    @staticmethod
    def text(text: str, summary: str = "") -> "ToolOutcome":
        return ToolOutcome(content=[{"type": "text", "text": text}], summary=summary)

    @staticmethod
    def error(text: str) -> "ToolOutcome":
        return ToolOutcome(content=[{"type": "text", "text": text}], is_error=True, summary=text[:160])
