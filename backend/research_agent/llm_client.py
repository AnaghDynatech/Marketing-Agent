"""Microsoft Foundry client (OpenAI Responses API) shared by the Research Agent's model calls.

The topic writer (improved.py), the web search fill (web_fill.py), the scope judge (scope_judge/judge.py) and the
Video Agent all call the model through `ResearchLLM`:
- `_request_topics`: one forced function call that returns the model's raw `topics` list; the caller checks it.
- `_call_with_fallback`: one request, tried on the fallback deployment when the main one fails.
- `_extract_citations`: the links a web_search answer really cited, never links in the model's own words.

Also here: the caption / brief limits and checks every topic writer uses, the last-resort trim, the retry note and
the process-log lines for each model call (trace.py).
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from openai import APIError, OpenAI

from content_agent import usage as usage_log

from . import trace
from .config import AzureOpenAIConfig

logger = logging.getLogger(__name__)

_IST = timezone(timedelta(hours=5, minutes=30))

MAX_CAPTION_CHARS = 300
MAX_BRIEF_WORDS = 40
MAX_REPEAT_OPENERS = 1  # "Learn how" / "Explore how" / "Watch how" at most once per list

_REPEAT_OPENER_RE = re.compile(r"^\s*(learn|explore|watch)\s+how\b", re.IGNORECASE)
_BANNED_BRIEF_RE = re.compile(r"\b(timely|high-impact)\b", re.IGNORECASE)


def _today_ist() -> str:
    return datetime.now(tz=_IST).date().isoformat()


_OWN_TOPIC_PROMPT = """You are the Research Agent of a B2B marketing system for a Microsoft Gold \
Partner. A user in the industry "{industry}" has written their own topic idea, with no research \
behind it. Write a caption and short brief for it.

Rules:
- Add no fact that is not directly implied by the topic name itself. Do not invent statistics, \
dates, product names or features that are not already in the topic name.
- caption: LinkedIn tone for a company audience, at most 300 characters, no emojis. One hook \
sentence, then one supporting sentence.
- short_brief: 1 to 2 sentences, at most 40 words, on why a company audience would care. Do not \
use the words "timely" or "high-impact"."""

_OWN_TOPIC_TOOL_SCHEMA = {
    "type": "function",
    "name": "submit_caption",
    "description": "Submit the caption and short brief for this user-provided topic.",
    "parameters": {
        "type": "object",
        "properties": {
            "caption": {"type": "string"},
            "short_brief": {"type": "string"},
        },
        "required": ["caption", "short_brief"],
        "additionalProperties": False,
    },
    "strict": True,
}


class LLMRankingError(Exception):
    pass


# ---------------------------------------------------------------------------
# Response helpers
# ---------------------------------------------------------------------------

def _function_call_item(response, name: str):
    return next(
        (
            item
            for item in response.output
            if getattr(item, "type", None) == "function_call" and getattr(item, "name", None) == name
        ),
        None,
    )


def _extract_citations(response) -> list[tuple[str, str]]:
    """Pulls (title, url) pairs out of a web_search response's URL citations -
    the real, actually-found results, as opposed to anything the model might
    say in its own words."""
    seen: dict[str, str] = {}
    for item in response.output:
        if getattr(item, "type", None) != "message":
            continue
        for part in getattr(item, "content", None) or []:
            for annotation in getattr(part, "annotations", None) or []:
                url = getattr(annotation, "url", None)
                if not url or url in seen:
                    continue
                seen[url] = getattr(annotation, "title", None) or url
    return [(title, url) for url, title in seen.items()]


def _trim(text: str, *, max_chars: int | None = None, max_words: int | None = None) -> str:
    """Last-resort trim: cut to the limit, then back off to the end of the last
    full sentence if there is one in the second half, else the last full word."""
    cut = text
    if max_words is not None and len(cut.split()) > max_words:
        cut = " ".join(cut.split()[:max_words])
    if max_chars is not None and len(cut) > max_chars:
        cut = cut[: max_chars - 1]  # leave room for the closing full stop
    if cut == text:
        return text
    last_end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if cut.endswith((".", "!", "?")):
        return cut
    if last_end >= len(cut) // 2:
        return cut[: last_end + 1]
    return cut.rsplit(" ", 1)[0].rstrip(",;:- ") + "."


def _retry_note(problems: list[str]) -> str:
    shown = problems[:8]
    return (
        "\n\nYour previous answer broke these rules. Return the full corrected list:\n"
        + "\n".join(f"- {p}" for p in shown)
    )


# ---------------------------------------------------------------------------
# Process log (research_agent/trace.py): what the model was asked and answered
# ---------------------------------------------------------------------------

def trace_prompt(instructions: str, input_text: str) -> None:
    """The topic call's instructions (once per run) and input, for the run's process log."""
    if not trace.enabled():
        return
    if trace.once("rank_instructions"):
        trace.log("  Instructions to the model (the same for every call of this run; shown once):\n%s",
                  trace.indent(instructions))
    trace.log("  Input to the model:\n%s", trace.indent(input_text))


def trace_attempt(attempt: int) -> None:
    trace.log("  Model call %d%s", attempt,
              " (retry, with the broken rules listed at the end of the input)" if attempt == 2 else "")


def trace_checks(kept_count: int, problems: list[str], attempt: int) -> None:
    if not trace.enabled():
        return
    if not problems:
        trace.log("    The answer passed the code checks: %d usable topics.", kept_count)
        return
    trace.log("    The answer broke %d rule(s); %d topics are usable:\n%s", len(problems), kept_count,
              trace.indent("\n".join(f"- {p}" for p in problems)))
    trace.log("    %s", "Asking once more with these listed." if attempt == 1 else
              "Keeping this answer; the code repairs what it can (trims long text).")


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------

class ResearchLLM:
    def __init__(self, config: AzureOpenAIConfig, client_wrapper=None):
        """`client_wrapper`: optional, wraps the OpenAI client (the research pipeline passes LangSmith's, so every
        model call is recorded in the run's trace; see ls_tracing.py)."""
        if not config.endpoint or not config.api_key or not config.deployment:
            raise LLMRankingError(
                "Foundry model is not configured: set AZURE_OPENAI_ENDPOINT, "
                "AZURE_OPENAI_API_KEY and AZURE_OPENAI_RESEARCH_DEPLOYMENT "
                "(see backend/.env.example)."
            )
        self._config = config
        client = OpenAI(base_url=config.endpoint, api_key=config.api_key)
        self._client = client_wrapper(client) if client_wrapper else client

    def _call_with_fallback(self, build_kwargs):
        deployments = [self._config.deployment]
        if self._config.fallback_deployment:
            deployments.append(self._config.fallback_deployment)

        last_error: Exception | None = None
        for deployment in deployments:
            kwargs = build_kwargs(deployment)
            if self._config.reasoning_effort:
                kwargs["reasoning"] = {"effort": self._config.reasoning_effort}
            try:
                try:
                    response = self._client.responses.create(**kwargs)
                except TypeError:
                    kwargs.pop("reasoning", None)
                    response = self._client.responses.create(**kwargs)
                usage_log.record(response, "research")  # counted when the Assistant runs the Research Agent
                return response
            except APIError as exc:
                logger.warning("Deployment %r failed: %s", deployment, exc)
                trace.log("    Model deployment %r failed: %s", deployment, exc)
                last_error = exc
        raise LLMRankingError(f"all deployments failed: {last_error}")

    def _request_topics(self, instructions: str, input_text: str, tool: dict) -> list[Any]:
        """One forced-function-call request. Returns the raw `topics` list."""
        tool_name = tool["name"]

        def build_kwargs(deployment: str) -> dict[str, Any]:
            return dict(
                model=deployment,
                instructions=instructions,
                input=input_text,
                tools=[tool],
                tool_choice={"type": "function", "name": tool_name},
            )

        started = time.monotonic()
        response = self._call_with_fallback(build_kwargs)
        trace.log("    The model answered in %.1f s (%s).", time.monotonic() - started, trace.usage_text(response))

        call_item = _function_call_item(response, tool_name)
        if call_item is None:
            raise LLMRankingError("model did not return a tool call")

        try:
            payload = json.loads(call_item.arguments)
        except json.JSONDecodeError as exc:
            raise LLMRankingError(f"model returned invalid JSON: {exc}") from exc

        topics = payload.get("topics") if isinstance(payload, dict) else None
        if not isinstance(topics, list):
            raise LLMRankingError("model returned no 'topics' list")
        if trace.enabled():
            trace.log("    Its raw answer (the %s call, %d topics):\n%s", tool_name, len(topics),
                      trace.indent(json.dumps(topics, indent=2, ensure_ascii=False)))
        return topics

    def generate_own_topic_caption(self, industry: str, topic_name: str) -> dict:
        """Writes a caption + short_brief for a topic the user typed themselves
        (no fetched source behind it) - used only when the caller didn't
        supply its own caption/brief."""
        instructions = _OWN_TOPIC_PROMPT.format(industry=industry)

        def build_kwargs(deployment: str) -> dict[str, Any]:
            return dict(
                model=deployment,
                instructions=instructions,
                input=f"Topic: {topic_name}",
                tools=[_OWN_TOPIC_TOOL_SCHEMA],
                tool_choice={"type": "function", "name": "submit_caption"},
            )

        response = self._call_with_fallback(build_kwargs)
        call_item = _function_call_item(response, "submit_caption")
        if call_item is None:
            raise LLMRankingError("model did not return a tool call")

        try:
            payload = json.loads(call_item.arguments)
        except json.JSONDecodeError as exc:
            raise LLMRankingError(f"model returned invalid JSON: {exc}") from exc

        return {
            "caption": _trim(str(payload.get("caption", "")).strip(), max_chars=MAX_CAPTION_CHARS),
            "short_brief": _trim(str(payload.get("short_brief", "")).strip(), max_words=MAX_BRIEF_WORDS),
        }