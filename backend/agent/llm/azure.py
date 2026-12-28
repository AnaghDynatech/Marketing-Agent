"""GPT models on Azure AI Foundry through the Responses API (the `/openai/v1` endpoint the app's other agents use).

Ported from Docupilot's fd_agent/llm/openai_azure.py (Responses path), made synchronous: the agent loop runs in a
background thread. Unlike the app's other agents, the model is NOT forced to call one function: it gets every tool and
chooses (tool choice "auto").

- Stateless (`store=False`): the app keeps the history in its own tables and sends it each time.
- The model's output items (its encrypted reasoning, text and function calls) are sent back unchanged on the next
  call, so it keeps its train of thought between tool calls and the request hits the prompt cache. A deployment that
  rejects encrypted reasoning is retried without it, and remembered.
- The main deployment, then the fallback deployment if one is set (as research_agent/llm_client.py does).
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import threading
from collections.abc import Iterator
from typing import Any

from agent.config import AgentConfig
from agent.llm.base import SPLIT_MARK, LLMProvider, parse_tool_arguments
from agent.llm.types import ChatMessage, LLMError, LLMResponse, StreamEvent, ToolSpec, Usage

log = logging.getLogger(__name__)

_RESPONSES_ITEM_TYPES = {"reasoning", "message", "function_call"}
BETWEEN_MESSAGES = "\n\n"  # a reply can come as several messages: each is its own paragraph, also while it streams


def _output_value(items: list[dict[str, Any]]) -> str | list[dict[str, Any]]:
    """function_call_output.output: a string when text-only, else a list of input_text items."""
    if not items:
        return "(no output)"
    if all(i["type"] == "input_text" for i in items):
        return "\n".join(i["text"] for i in items)
    return items


def _merge_output(output: str | list[dict[str, Any]], parts: list[dict[str, Any]]) -> str | list[dict[str, Any]]:
    items = [{"type": "input_text", "text": output}] if isinstance(output, str) else list(output)
    return _output_value(items + parts)


def is_responses_raw(raw: Any) -> bool:
    return isinstance(raw, list) and bool(raw) and all(
        isinstance(i, dict) and i.get("type") in _RESPONSES_ITEM_TYPES for i in raw
    )


def to_responses_input(messages: list[ChatMessage], provider: str, model: str) -> list[dict[str, Any]]:
    """The conversation as Responses API input items."""
    items: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "assistant":
            if m.provider == provider and m.model == model and is_responses_raw(m.provider_raw):
                items.extend(copy.deepcopy(m.provider_raw))  # reasoning + message + function_call items, verbatim
                continue
            text = "".join(b.get("text", "") for b in m.content if b.get("type") == "text")
            if text:
                items.append({"role": "assistant", "content": text})
            for b in m.content:
                if b.get("type") == "tool_use":
                    items.append(
                        {
                            "type": "function_call", "call_id": b["id"], "name": b["name"],
                            "arguments": json.dumps(b.get("input", {}), ensure_ascii=False),
                        }
                    )
            continue

        outputs: list[dict[str, Any]] = []
        parts: list[dict[str, Any]] = []
        for b in m.content:
            t = b.get("type")
            if t == "tool_result":
                content = [
                    {"type": "input_text", "text": c["text"]}
                    for c in b.get("content", [])
                    if c.get("type") == "text" and c.get("text")
                ]
                if b.get("is_error"):
                    content.insert(0, {"type": "input_text", "text": "ERROR:"})
                outputs.append({"type": "function_call_output", "call_id": b["tool_use_id"], "output": _output_value(content)})
            elif t == "text" and b.get("text"):
                parts.append({"type": "input_text", "text": b["text"]})
            elif t == "image" and b.get("data"):
                # An image a person added to their chat, described once by the small model (agent/files.py).
                media = b.get("media_type") or "image/jpeg"
                parts.append({"type": "input_image", "image_url": f"data:{media};base64,{b['data']}"})
        if outputs:
            if parts:
                # Text after tool results (the <current_state> snapshot) rides inside the last tool output: a new user
                # message would start a new turn, dropping the reasoning chain and the cache.
                outputs[-1]["output"] = _merge_output(outputs[-1]["output"], parts)
            items.extend(outputs)
        elif parts:
            items.append({"role": "user", "content": parts})
    return items


def to_responses_tools(tools: list[ToolSpec] | None) -> list[dict[str, Any]] | None:
    if not tools:
        return None
    return [
        {"type": "function", "name": t.name, "description": t.description, "parameters": t.parameters, "strict": False}
        for t in tools
    ]


def to_responses_tool_choice(tools: list[ToolSpec] | None, must_use: tuple[str, ...]) -> dict[str, Any] | None:
    """Makes the model start with one of `must_use`. All the tools are still sent, so the cached prompt still matches."""
    names = [t.name for t in tools or [] if t.name in must_use]
    if not names:
        return None
    return {"type": "allowed_tools", "mode": "required", "tools": [{"type": "function", "name": n} for n in names]}


def response_to_llm(resp: Any, provider: str, model: str) -> LLMResponse:
    """A Responses API `Response` as the neutral LLMResponse (its output items kept as raw, for replay)."""
    text_parts: list[str] = []
    tool_uses: list[dict[str, Any]] = []
    raw: list[dict[str, Any]] = []
    refused = False
    for o in resp.output or []:
        if o.type not in _RESPONSES_ITEM_TYPES:
            continue
        raw.append(o.model_dump(exclude_none=True))
        if o.type == "message":
            if text_parts:
                text_parts.append(BETWEEN_MESSAGES)
            for c in o.content or []:
                if c.type == "output_text":
                    text_parts.append(c.text)
                elif c.type == "refusal":
                    refused = True
                    text_parts.append(c.refusal)
        elif o.type == "function_call":
            tool_uses.append({"type": "tool_use", "id": o.call_id, "name": o.name, "input": parse_tool_arguments(o.arguments or "")})
    content: list[dict[str, Any]] = []
    text = "".join(text_parts)
    if text:
        content.append({"type": "text", "text": text})
    content.extend(tool_uses)
    reason = getattr(getattr(resp, "incomplete_details", None), "reason", None)
    if reason == "max_output_tokens":
        stop = "max_tokens"
    elif refused or reason == "content_filter":
        stop = "refusal"
    elif tool_uses:
        stop = "tool_use"
    else:
        stop = "end_turn"
    u = resp.usage
    details = getattr(u, "input_tokens_details", None) if u else None
    usage = Usage(
        input_tokens=(u.input_tokens or 0) if u else 0,
        output_tokens=(u.output_tokens or 0) if u else 0,
        cached_tokens=(getattr(details, "cached_tokens", 0) or 0) if details else 0,
    )
    return LLMResponse(content=content, stop_reason=stop, usage=usage, raw=raw or None, model=model, provider=provider)


class AzureProvider(LLMProvider):
    name = "azure_openai"

    def __init__(self, config: AgentConfig) -> None:
        self._config = config
        self.model = config.deployment
        self.small_model = config.small_deployment or config.deployment
        self.context_window = config.context_window
        self.max_output_tokens = config.max_output_tokens
        self._client = None
        self._lock = threading.Lock()
        self._reasoning_items = True  # send encrypted reasoning back (turned off if the deployment rejects it)

    @property
    def configured(self) -> bool:
        return bool(self._config.endpoint and self._config.api_key and self._config.deployment)

    def _get_client(self):
        if not self.configured:
            raise LLMError(
                "The Assistant's model is not set up: set AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY and "
                "AGENT_DEPLOYMENT (or AZURE_OPENAI_RESEARCH_DEPLOYMENT) in backend/.env."
            )
        with self._lock:
            if self._client is None:
                from openai import OpenAI

                self._client = OpenAI(
                    base_url=self._config.endpoint.rstrip("/") + "/",
                    api_key=self._config.api_key,
                    timeout=self._config.request_timeout,
                    max_retries=2,
                )
        return self._client

    def _kwargs(self, max_tokens: int, system: str, tools: list[ToolSpec] | None) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "instructions": system.replace(SPLIT_MARK, "\n\n"),
            "max_output_tokens": max_tokens,
            "store": False,
        }
        if self._reasoning_items:
            kwargs["include"] = ["reasoning.encrypted_content"]
        if self._config.reasoning_effort:
            kwargs["reasoning"] = {"effort": self._config.reasoning_effort}
        stable = system.partition(SPLIT_MARK)[0]
        kwargs["prompt_cache_key"] = "ma-" + hashlib.sha256(stable.encode("utf-8")).hexdigest()[:24]
        rt = to_responses_tools(tools)
        if rt:
            kwargs["tools"] = rt
        return kwargs

    def _deployments(self, small: bool) -> list[str]:
        first = self.small_model if small else self.model
        out = [first]
        if self._config.fallback_deployment and self._config.fallback_deployment != first:
            out.append(self._config.fallback_deployment)
        return out

    def _create(self, messages: list[ChatMessage], kwargs: dict[str, Any], stream: bool, small: bool = False):
        """(response or stream, the deployment that answered). Tries the main deployment, then the fallback."""
        from openai import APIError, BadRequestError

        client = self._get_client()
        last: Exception | None = None
        for model in self._deployments(small):
            input_items = to_responses_input(messages, self.name, model)
            call = {**kwargs, "model": model}
            try:
                try:
                    return client.responses.create(input=input_items, stream=stream, **call), model
                except BadRequestError as e:
                    # Deployments that are not reasoning models reject encrypted reasoning: retry without, remember.
                    if "include" in call and ("reasoning" in str(e).lower() or "encrypted" in str(e).lower()):
                        self._reasoning_items = False
                        kwargs.pop("include", None)
                        call.pop("include", None)
                        call.pop("reasoning", None)
                        return client.responses.create(input=input_items, stream=stream, **call), model
                    raise
            except APIError as e:
                log.warning("Assistant model deployment %r failed: %s", model, e)
                last = e
        raise LLMError(f"The AI model could not be reached: {last}")

    def stream(
        self,
        *,
        system: str,
        messages: list[ChatMessage],
        tools: list[ToolSpec] | None = None,
        max_tokens: int | None = None,
        must_use: tuple[str, ...] = (),
    ) -> Iterator[StreamEvent]:
        from openai import APIError

        kwargs = self._kwargs(max_tokens or self.max_output_tokens, system, tools)
        choice = to_responses_tool_choice(tools, must_use)
        if choice:
            kwargs["tool_choice"] = choice
        stream, model = self._create(messages, kwargs, stream=True)
        final = None
        wrote_in: tuple[Any] | None = None  # which message the last words were for
        try:
            for ev in stream:
                t = ev.type
                if t == "response.output_text.delta":
                    item = getattr(ev, "output_index", None)
                    if wrote_in is not None and item != wrote_in[0]:
                        yield StreamEvent(type="text", text=BETWEEN_MESSAGES)
                    wrote_in = (item,)
                    yield StreamEvent(type="text", text=ev.delta)
                elif t == "response.output_item.added" and getattr(ev.item, "type", "") == "function_call":
                    yield StreamEvent(type="tool_start", tool_id=ev.item.call_id, tool_name=ev.item.name)
                elif t in ("response.completed", "response.incomplete"):
                    final = ev.response
                elif t == "response.failed":
                    err = getattr(ev.response, "error", None)
                    raise LLMError(f"The AI model failed: {getattr(err, 'message', None) or err}")
                elif t == "error":
                    raise LLMError(f"The AI model's stream failed: {getattr(ev, 'message', ev)}")
        except APIError as e:
            raise LLMError(f"The AI model's stream failed: {e}") from e
        finally:
            close = getattr(stream, "close", None)
            if close is not None:
                try:
                    close()
                except Exception:  # noqa: BLE001 - closing an already-finished stream
                    pass
        if final is None:
            raise LLMError("The AI model's stream ended without an answer.")
        yield StreamEvent(type="done", response=response_to_llm(final, self.name, model))

    def complete(
        self, *, system: str, messages: list[ChatMessage], max_tokens: int = 4_000, small: bool = False
    ) -> LLMResponse:
        kwargs = self._kwargs(max_tokens, system, None)
        resp, model = self._create(messages, kwargs, stream=False, small=small)
        return response_to_llm(resp, self.name, model)
