"""Configuration for the Research Agent, loaded from environment variables / .env."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent

load_dotenv(BACKEND_DIR / ".env")

# How many topics a caller may ask for (e.g. a UI offering 5/10/15/...) -
# shared by the CLI and the API so both validate the same way.
MIN_TOPICS_PER_RUN = 1
MAX_TOPICS_PER_RUN = 10


@dataclass(frozen=True)
class AzureOpenAIConfig:
    """Connection to a Microsoft Foundry model via the OpenAI SDK's v1-compatible endpoint."""

    endpoint: str  # e.g. https://<resource>.services.ai.azure.com/openai/v1
    api_key: str
    deployment: str  # the Foundry deployment/model name, e.g. gpt-5-mini
    fallback_deployment: str | None
    reasoning_effort: str | None


@dataclass(frozen=True)
class ResearchConfig:
    topics_per_run: int
    candidates_per_source: int
    max_candidates_to_llm: int
    request_timeout_seconds: int
    transcript_excerpt_chars: int
    azure: AzureOpenAIConfig
    # Marketing team's rules: articles older than this many days (or with no date) are not used, and when the blog
    # sources give fewer topics than asked for, a web search looks for the missing ones.
    max_article_age_days: int = 15
    web_fill: bool = True
    # Improved version only (Marketing team): every topic is a major or a minor update, labelled by the model. A
    # major update counts only if its first article is from the last `major_window_days` days, a minor one from the
    # last `minor_window_days` days, both counted back in whole days (IST) from the day of the run. Major updates get
    # `major_score_boost` extra points. The model sees the topics made in the last `topic_history_days` days
    # (topic_history.py): it must never make one of them again, and it tells something new from something already
    # known. Longer than the minor window, since a fresh recap of older news can still pass that window.
    major_window_days: int = 7
    minor_window_days: int = 14
    major_score_boost: int = 5
    topic_history_days: int = 30


def load_config() -> ResearchConfig:
    azure = AzureOpenAIConfig(
        endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", ""),
        api_key=os.getenv("AZURE_OPENAI_API_KEY", ""),
        deployment=os.getenv("AZURE_OPENAI_RESEARCH_DEPLOYMENT", ""),
        fallback_deployment=os.getenv("AZURE_OPENAI_RESEARCH_FALLBACK_DEPLOYMENT") or None,
        reasoning_effort=os.getenv("AZURE_OPENAI_RESEARCH_REASONING_EFFORT", "low") or None,
    )

    return ResearchConfig(
        topics_per_run=int(os.getenv("RESEARCH_TOPICS_PER_RUN", "10")),
        candidates_per_source=int(os.getenv("RESEARCH_CANDIDATES_PER_SOURCE", "5")),
        max_candidates_to_llm=int(os.getenv("RESEARCH_MAX_CANDIDATES_TO_LLM", "60")),
        request_timeout_seconds=int(os.getenv("RESEARCH_HTTP_TIMEOUT", "15")),
        transcript_excerpt_chars=int(os.getenv("RESEARCH_TRANSCRIPT_EXCERPT_CHARS", "1500")),
        azure=azure,
        max_article_age_days=int(os.getenv("RESEARCH_MAX_ARTICLE_AGE_DAYS", "15")),
        web_fill=os.getenv("RESEARCH_WEB_FILL", "1").strip().lower() not in ("0", "false", "no", "off"),
        major_window_days=int(os.getenv("RESEARCH_MAJOR_WINDOW_DAYS", "7")),
        minor_window_days=int(os.getenv("RESEARCH_MINOR_WINDOW_DAYS", "14")),
        major_score_boost=int(os.getenv("RESEARCH_MAJOR_SCORE_BOOST", "5")),
        topic_history_days=int(os.getenv("RESEARCH_TOPIC_HISTORY_DAYS", "30")),
    )
