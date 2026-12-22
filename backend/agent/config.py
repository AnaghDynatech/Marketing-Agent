"""The Assistant's settings, read from backend/.env (all optional; the defaults reuse the app's Azure AI Foundry setup).

| Setting | Default | Meaning |
| --- | --- | --- |
| AGENT_PROVIDER | azure | `azure` (Azure AI Foundry) or `fake` (scripted answers, for tests and offline UI work) |
| AGENT_AZURE_OPENAI_ENDPOINT / _API_KEY | AZURE_OPENAI_ENDPOINT / _API_KEY | a `/openai/v1` endpoint and its key |
| AGENT_DEPLOYMENT | AZURE_OPENAI_RESEARCH_DEPLOYMENT | the model that runs the agent loop (gpt-5-mini today) |
| AGENT_FALLBACK_DEPLOYMENT | (none) | tried when the main deployment fails |
| AGENT_SMALL_DEPLOYMENT | AGENT_DEPLOYMENT | chat titles and summaries of long chats |
| AGENT_REASONING_EFFORT | medium | minimal / low / medium / high; empty to leave it to the model |
| AGENT_MAX_STEPS | 25 | model calls per turn before the agent pauses |
| AGENT_MAX_OUTPUT_TOKENS | 8000 | per model call |
| AGENT_CONTEXT_WINDOW | 128000 | tokens the model can read; long chats are summarized before they reach it |
| AGENT_COMPACTION_TRIGGER_RATIO | 0.6 | summarize older turns when the prompt reaches this share of the window |
| AGENT_COMPACTION_KEEP_TURNS | 4 | most recent user turns always kept word for word |
| AGENT_REQUEST_TIMEOUT | 300 | seconds per model call |
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")


@dataclass(frozen=True)
class AgentConfig:
    provider: str
    endpoint: str
    api_key: str
    deployment: str
    fallback_deployment: str | None
    small_deployment: str
    reasoning_effort: str | None
    max_steps: int
    max_output_tokens: int
    context_window: int
    compaction_trigger_ratio: float
    compaction_keep_turns: int
    request_timeout: float


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


def load_config() -> AgentConfig:
    deployment = os.getenv("AGENT_DEPLOYMENT") or os.getenv("AZURE_OPENAI_RESEARCH_DEPLOYMENT", "")
    effort = os.getenv("AGENT_REASONING_EFFORT")
    return AgentConfig(
        provider=(os.getenv("AGENT_PROVIDER") or "azure").strip().lower(),
        endpoint=os.getenv("AGENT_AZURE_OPENAI_ENDPOINT") or os.getenv("AZURE_OPENAI_ENDPOINT", ""),
        api_key=os.getenv("AGENT_AZURE_OPENAI_API_KEY") or os.getenv("AZURE_OPENAI_API_KEY", ""),
        deployment=deployment,
        fallback_deployment=os.getenv("AGENT_FALLBACK_DEPLOYMENT") or None,
        small_deployment=os.getenv("AGENT_SMALL_DEPLOYMENT") or deployment,
        reasoning_effort=("medium" if effort is None else effort.strip()) or None,
        max_steps=max(1, _int("AGENT_MAX_STEPS", 25)),
        max_output_tokens=max(1000, _int("AGENT_MAX_OUTPUT_TOKENS", 8000)),
        context_window=max(8000, _int("AGENT_CONTEXT_WINDOW", 128_000)),
        compaction_trigger_ratio=min(0.95, max(0.2, _float("AGENT_COMPACTION_TRIGGER_RATIO", 0.6))),
        compaction_keep_turns=max(1, _int("AGENT_COMPACTION_KEEP_TURNS", 4)),
        request_timeout=max(30.0, _float("AGENT_REQUEST_TIMEOUT", 300.0)),
    )
