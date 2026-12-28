"""The Assistant's model layer (agent/llm): the chat as Responses API input, the model's output back as tool calls and
text, stop reasons, replay of the model's own output items, and the Azure provider's fallbacks.

No network: a stand-in client plays the Azure AI Foundry endpoint.
"""
from __future__ import annotations

from types import SimpleNamespace as NS

import httpx
import pytest
from openai import APIConnectionError, BadRequestError

from agent.config import load_config
from agent.llm.azure import AzureProvider, response_to_llm, to_responses_input, to_responses_tools
from agent.llm.base import SPLIT_MARK, parse_tool_arguments
from agent.llm.types import ChatMessage, LLMError, ToolSpec

REQUEST = httpx.Request("POST", "https://example.test/openai/v1/responses")


class Item(NS):
    """An output item of a Responses API response (only what the provider reads)."""

    def model_dump(self, exclude_none: bool = True):
        out = {}
        for k, v in vars(self).items():
            if v is None and exclude_none:
                continue
            out[k] = [c.model_dump() if isinstance(c, Item) else c for c in v] if isinstance(v, list) else v
        return out


def message_item(text: str = "", refusal: str = "") -> Item:
    content = [Item(type="output_text", text=text)] if text else []
    if refusal:
        content.append(Item(type="refusal", refusal=refusal))
    return Item(type="message", id="msg_1", role="assistant", content=content)


def call_item(name: str, arguments: str, call_id: str = "call_1") -> Item:
    return Item(type="function_call", id=f"fc_{call_id}", call_id=call_id, name=name, arguments=arguments)


def response(*items: Item, incomplete: str | None = None, usage=(120, 30, 100)) -> NS:
    return NS(
        output=list(items),
        incomplete_details=NS(reason=incomplete) if incomplete else None,
        usage=NS(input_tokens=usage[0], output_tokens=usage[1], input_tokens_details=NS(cached_tokens=usage[2])),
    )


# ---------------------------------------------------------------------------
# chat -> Responses input


def test_person_text_becomes_a_user_message():
    items = to_responses_input([ChatMessage("user", [{"type": "text", "text": "Hi"}])], "azure_openai", "gpt-5-mini")
    assert items == [{"role": "user", "content": [{"type": "input_text", "text": "Hi"}]}]


def test_tool_calls_and_results_become_function_items_with_error_prefix():
    msgs = [
        ChatMessage("user", [{"type": "text", "text": "Topics?"}]),
        ChatMessage(
            "assistant",
            [
                {"type": "text", "text": "Looking."},
                {"type": "tool_use", "id": "c1", "name": "list_topics", "input": {"days": 7}},
                {"type": "tool_use", "id": "c2", "name": "read_topic", "input": {"topic_id": 9}},
            ],
        ),
        ChatMessage(
            "user",
            [
                {"type": "tool_result", "tool_use_id": "c1", "content": [{"type": "text", "text": "2 topics"}]},
                {"type": "tool_result", "tool_use_id": "c2", "is_error": True, "content": [{"type": "text", "text": "There is no topic 9."}]},
                {"type": "text", "text": "<current_state>…</current_state>"},
            ],
        ),
    ]
    items = to_responses_input(msgs, "azure_openai", "gpt-5-mini")
    assert items[1] == {"role": "assistant", "content": "Looking."}
    assert items[2] == {"type": "function_call", "call_id": "c1", "name": "list_topics", "arguments": '{"days": 7}'}
    assert items[3]["call_id"] == "c2"
    assert items[4] == {"type": "function_call_output", "call_id": "c1", "output": "2 topics"}
    # an error result starts with ERROR:, and the state snapshot rides in the last output (not a new user turn)
    assert items[5]["call_id"] == "c2"
    assert items[5]["output"] == "ERROR:\nThere is no topic 9.\n<current_state>…</current_state>"
    assert len(items) == 6


def test_the_models_own_output_items_are_replayed_only_to_the_same_deployment():
    raw = [
        {"type": "reasoning", "id": "rs_1", "encrypted_content": "xyz", "summary": []},
        {"type": "function_call", "call_id": "c1", "name": "list_topics", "arguments": "{}"},
    ]
    msg = ChatMessage(
        "assistant", [{"type": "tool_use", "id": "c1", "name": "list_topics", "input": {}}],
        provider_raw=raw, provider="azure_openai", model="gpt-5-mini",
    )
    assert to_responses_input([msg], "azure_openai", "gpt-5-mini") == raw
    other = to_responses_input([msg], "azure_openai", "gpt-5.1")  # the fallback deployment can't read the reasoning
    assert other == [{"type": "function_call", "call_id": "c1", "name": "list_topics", "arguments": "{}"}]


def test_tools_are_offered_without_strict_mode():
    tools = to_responses_tools([ToolSpec("list_assets", "List assets", {"type": "object", "properties": {}})])
    assert tools == [
        {"type": "function", "name": "list_assets", "description": "List assets",
         "parameters": {"type": "object", "properties": {}}, "strict": False}
    ]
    assert to_responses_tools([]) is None


# ---------------------------------------------------------------------------
# Responses output -> LLMResponse


def test_text_and_tool_calls_with_usage_and_raw_items():
    r = response_to_llm(
        response(message_item("Let me check."), call_item("search_posts", '{"query": "copilot"}')), "azure_openai", "m"
    )
    assert r.text == "Let me check."
    assert r.tool_uses == [{"type": "tool_use", "id": "call_1", "name": "search_posts", "input": {"query": "copilot"}}]
    assert r.stop_reason == "tool_use"
    assert (r.usage.input_tokens, r.usage.output_tokens, r.usage.cached_tokens) == (120, 30, 100)
    assert [i["type"] for i in r.raw] == ["message", "function_call"]


@pytest.mark.parametrize(
    "items,incomplete,stop",
    [
        ((message_item("Done."),), None, "end_turn"),
        ((message_item("Half"),), "max_output_tokens", "max_tokens"),
        ((message_item(refusal="I can't help with that."),), None, "refusal"),
        ((message_item("x"),), "content_filter", "refusal"),
    ],
)
def test_stop_reasons(items, incomplete, stop):
    assert response_to_llm(response(*items, incomplete=incomplete), "azure_openai", "m").stop_reason == stop


def test_broken_tool_arguments_are_kept_for_the_model_to_fix():
    r = response_to_llm(response(call_item("read_post", '{"post_id": 4')), "azure_openai", "m")
    assert r.tool_uses[0]["input"] == {"__invalid_json__": '{"post_id": 4'}
    assert parse_tool_arguments("") == {}
    assert parse_tool_arguments("[1, 2]") == {"__invalid_json__": "[1, 2]"}


# ---------------------------------------------------------------------------
# the Azure provider, against a stand-in client


class FakeResponses:
    def __init__(self, behaviours):
        self.behaviours = list(behaviours)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        b = self.behaviours.pop(0)
        if isinstance(b, Exception):
            raise b
        return b


def provider(monkeypatch, behaviours, fallback: str | None = None) -> tuple[AzureProvider, FakeResponses]:
    monkeypatch.setenv("AGENT_AZURE_OPENAI_ENDPOINT", "https://example.test/openai/v1")
    monkeypatch.setenv("AGENT_AZURE_OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("AGENT_DEPLOYMENT", "main-model")
    monkeypatch.setenv("AGENT_SMALL_DEPLOYMENT", "small-model")
    monkeypatch.setenv("AGENT_REASONING_EFFORT", "medium")
    if fallback:
        monkeypatch.setenv("AGENT_FALLBACK_DEPLOYMENT", fallback)
    else:
        monkeypatch.delenv("AGENT_FALLBACK_DEPLOYMENT", raising=False)
    p = AzureProvider(load_config())
    fake = FakeResponses(behaviours)
    p._client = NS(responses=fake)
    return p, fake


def stream_of(*events):
    return iter(events)


def test_two_messages_in_one_reply_are_two_paragraphs(monkeypatch):
    final = response(message_item("Which one?"), message_item("Pick a post."))
    events = stream_of(
        NS(type="response.output_text.delta", output_index=0, delta="Which "),
        NS(type="response.output_text.delta", output_index=0, delta="one?"),
        NS(type="response.output_text.delta", output_index=1, delta="Pick a post."),
        NS(type="response.completed", response=final),
    )
    p, _ = provider(monkeypatch, [events])
    out = list(p.stream(system="rules", messages=[ChatMessage("user", [{"type": "text", "text": "x"}])]))
    assert "".join(e.text for e in out if e.type == "text") == "Which one?\n\nPick a post."
    assert response_to_llm(final, "azure_openai", "m").content == [{"type": "text", "text": "Which one?\n\nPick a post."}]


def test_streaming_text_and_tool_calls(monkeypatch):
    final = response(message_item("Hi there"), call_item("list_topics", "{}"))
    events = stream_of(
        NS(type="response.output_text.delta", delta="Hi "),
        NS(type="response.output_text.delta", delta="there"),
        NS(type="response.output_item.added", item=NS(type="function_call", call_id="call_1", name="list_topics")),
        NS(type="response.completed", response=final),
    )
    p, fake = provider(monkeypatch, [events])
    out = list(p.stream(system="rules" + SPLIT_MARK + "summary", messages=[ChatMessage("user", [{"type": "text", "text": "x"}])],
                        tools=[ToolSpec("list_topics", "d", {"type": "object", "properties": {}})]))
    assert [e.type for e in out] == ["text", "text", "tool_start", "done"]
    assert out[-1].response.tool_uses[0]["name"] == "list_topics"
    call = fake.calls[0]
    assert call["model"] == "main-model" and call["stream"] is True and call["store"] is False
    assert call["include"] == ["reasoning.encrypted_content"] and call["reasoning"] == {"effort": "medium"}
    assert SPLIT_MARK not in call["instructions"]
    assert call["tools"][0]["name"] == "list_topics"
    assert "tool_choice" not in call  # the model decides


def test_a_reply_that_must_look_something_up_first(monkeypatch):
    final = response(call_item("list_topics", "{}"))
    p, fake = provider(monkeypatch, [stream_of(NS(type="response.completed", response=final)) for _ in range(2)])
    ask = {"system": "rules", "messages": [ChatMessage("user", [{"type": "text", "text": "x"}])], "must_use": ("list_topics", "read_topic")}
    tools = [ToolSpec(n, "d", {"type": "object", "properties": {}}) for n in ("list_topics", "save_note")]
    list(p.stream(**ask, tools=tools))
    list(p.stream(**ask))  # nothing to use
    assert fake.calls[0]["tool_choice"] == {
        "type": "allowed_tools", "mode": "required", "tools": [{"type": "function", "name": "list_topics"}],
    }
    assert [t["name"] for t in fake.calls[0]["tools"]] == ["list_topics", "save_note"]  # all of them, as always
    assert "tool_choice" not in fake.calls[1]


def test_prompt_cache_key_ignores_the_changing_part_of_the_system_prompt(monkeypatch):
    p, _ = provider(monkeypatch, [])
    a = p._kwargs(100, "rules" + SPLIT_MARK + "summary one", None)["prompt_cache_key"]
    b = p._kwargs(100, "rules" + SPLIT_MARK + "summary two", None)["prompt_cache_key"]
    c = p._kwargs(100, "other rules" + SPLIT_MARK, None)["prompt_cache_key"]
    assert a == b != c and a.startswith("ma-")


def test_falls_back_to_the_second_deployment(monkeypatch):
    p, fake = provider(monkeypatch, [APIConnectionError(request=REQUEST), response(message_item("ok"))], fallback="backup-model")
    r = p.complete(system="s", messages=[ChatMessage("user", [{"type": "text", "text": "x"}])])
    assert r.text == "ok" and r.model == "backup-model"
    assert [c["model"] for c in fake.calls] == ["main-model", "backup-model"]


def test_every_deployment_failing_is_a_plain_error(monkeypatch):
    p, _ = provider(monkeypatch, [APIConnectionError(request=REQUEST)])
    with pytest.raises(LLMError, match="could not be reached"):
        p.complete(system="s", messages=[ChatMessage("user", [{"type": "text", "text": "x"}])])


def test_a_deployment_that_rejects_encrypted_reasoning_is_retried_without_it(monkeypatch):
    rejected = BadRequestError(
        "reasoning.encrypted_content is not supported", response=httpx.Response(400, request=REQUEST), body=None
    )
    p, fake = provider(monkeypatch, [rejected, response(message_item("ok")), response(message_item("again"))])
    assert p.complete(system="s", messages=[ChatMessage("user", [{"type": "text", "text": "x"}])]).text == "ok"
    assert "include" in fake.calls[0] and "include" not in fake.calls[1] and "reasoning" not in fake.calls[1]
    p.complete(system="s", messages=[ChatMessage("user", [{"type": "text", "text": "y"}])])
    assert "include" not in fake.calls[2]  # remembered


def test_side_jobs_use_the_small_deployment(monkeypatch):
    p, fake = provider(monkeypatch, [response(message_item("Title"))])
    p.complete(system="s", messages=[ChatMessage("user", [{"type": "text", "text": "x"}])], small=True)
    assert fake.calls[0]["model"] == "small-model"


def test_a_failed_stream_is_a_plain_error(monkeypatch):
    events = stream_of(NS(type="response.failed", response=NS(error=NS(message="overloaded"))))
    p, _ = provider(monkeypatch, [events])
    with pytest.raises(LLMError, match="overloaded"):
        list(p.stream(system="s", messages=[ChatMessage("user", [{"type": "text", "text": "x"}])]))


def test_not_configured_says_what_to_set(monkeypatch):
    monkeypatch.setenv("AGENT_AZURE_OPENAI_ENDPOINT", "")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "")
    p = AzureProvider(load_config())
    with pytest.raises(LLMError, match="not set up"):
        p.complete(system="s", messages=[])
