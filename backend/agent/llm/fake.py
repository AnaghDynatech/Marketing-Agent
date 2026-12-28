"""A scripted model, for tests and for trying the page without Azure (AGENT_PROVIDER=fake).

Each model call takes the next item from `script`: an LLMResponse, or a function (system, messages, tools) ->
LLMResponse. When the script is empty it replies with a short note. Side jobs (titles, summaries) use `side_script`.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

from agent.llm.base import LLMProvider
from agent.llm.types import ChatMessage, LLMResponse, StreamEvent, ToolSpec, Usage

ScriptItem = LLMResponse | Callable[[str, list[ChatMessage], list[ToolSpec] | None], LLMResponse]


def text_response(text: str, stop_reason: str = "end_turn") -> LLMResponse:
    return LLMResponse(content=[{"type": "text", "text": text}], stop_reason=stop_reason, usage=Usage(100, 20))


def tool_response(*calls: tuple[str, dict[str, Any]], text: str = "", stop_reason: str = "tool_use") -> LLMResponse:
    content: list[dict[str, Any]] = []
    if text:
        content.append({"type": "text", "text": text})
    for i, (name, args) in enumerate(calls):
        content.append({"type": "tool_use", "id": f"call_{name}_{i}_{id(args) % 10_000}", "name": name, "input": args})
    return LLMResponse(content=content, stop_reason=stop_reason, usage=Usage(100, 20))


class FakeProvider(LLMProvider):
    name = "fake"

    def __init__(self, script: list[ScriptItem] | None = None, side_script: list[ScriptItem] | None = None,
                 context_window: int = 200_000) -> None:
        self.model = "fake-model"
        self.small_model = "fake-small"
        self.context_window = context_window
        self.max_output_tokens = 8_000
        self.script: list[ScriptItem] = list(script or [])
        self.side_script: list[ScriptItem] = list(side_script or [])
        self.calls: list[dict[str, Any]] = []

    def _next(self, script: list[ScriptItem], system, messages, tools) -> LLMResponse:
        if not script:
            return text_response("(Fake model) The Assistant's model is set to 'fake' (AGENT_PROVIDER in backend/.env).")
        item = script.pop(0)
        resp = item(system, messages, tools) if callable(item) else item
        resp.model = resp.model or self.model
        resp.provider = self.name
        return resp

    def stream(
        self,
        *,
        system: str,
        messages: list[ChatMessage],
        tools: list[ToolSpec] | None = None,
        max_tokens: int | None = None,
        must_use: tuple[str, ...] = (),
    ) -> Iterator[StreamEvent]:
        self.calls.append({"system": system, "messages": messages, "tools": tools, "must_use": must_use})
        resp = self._next(self.script, system, messages, tools)
        text = resp.text
        for i in range(0, len(text), 12):
            yield StreamEvent(type="text", text=text[i : i + 12])
        for tu in resp.tool_uses:
            yield StreamEvent(type="tool_start", tool_id=tu["id"], tool_name=tu["name"])
        yield StreamEvent(type="done", response=resp)

    def complete(
        self, *, system: str, messages: list[ChatMessage], max_tokens: int = 4_000, small: bool = False
    ) -> LLMResponse:
        self.calls.append({"system": system, "messages": messages, "tools": None, "side": True})
        if self.side_script:
            return self._next(self.side_script, system, messages, None)
        return text_response("Summary unavailable (fake model).")
