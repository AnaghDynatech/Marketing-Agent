"""Configuration for the Content Agent, loaded from the same .env as the
Research Agent (backend/.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass

from research_agent.config import AzureOpenAIConfig, BACKEND_DIR  # noqa: F401 (keeps load_dotenv side effect)

# How many post versions a caller may ask for per platform - the architecture
# doc assumes 3; keep it boundable the same way topics_per_run is.
MIN_VERSIONS_PER_POST = 1
MAX_VERSIONS_PER_POST = 5


@dataclass(frozen=True)
class ContentConfig:
    versions_per_post: int
    azure: AzureOpenAIConfig


def page_review_on() -> bool:
    """Whether a new one-pager is read line by line after it is written and only its weak lines are written again
    (content_agent/page_review.py). CONTENT_PAGE_REVIEW=0 switches it off: a page with problems is then written again
    in full, as before 28 Dec 2026."""
    return os.getenv("CONTENT_PAGE_REVIEW", "1").strip().lower() not in ("0", "false", "off", "no")


def load_config() -> ContentConfig:
    # Falls back to the Research deployment so Content works out of the box
    # against a Foundry resource that only has one model deployed; set
    # AZURE_OPENAI_CONTENT_DEPLOYMENT explicitly once a distinct model (the
    # architecture doc suggests gpt-5.4 at medium effort) is deployed.
    deployment = os.getenv("AZURE_OPENAI_CONTENT_DEPLOYMENT") or os.getenv(
        "AZURE_OPENAI_RESEARCH_DEPLOYMENT", ""
    )
    azure = AzureOpenAIConfig(
        endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", ""),
        api_key=os.getenv("AZURE_OPENAI_API_KEY", ""),
        deployment=deployment,
        fallback_deployment=os.getenv("AZURE_OPENAI_CONTENT_FALLBACK_DEPLOYMENT") or None,
        reasoning_effort=os.getenv("AZURE_OPENAI_CONTENT_REASONING_EFFORT", "medium") or None,
    )

    return ContentConfig(
        # One version unless the person asks for more (23 Dec 2026); the Content page and the Assistant both start here.
        versions_per_post=int(os.getenv("CONTENT_VERSIONS_PER_POST", "1")),
        azure=azure,
    )
