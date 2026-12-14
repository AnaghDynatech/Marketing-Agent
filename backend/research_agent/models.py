"""Data models shared across the Research Agent pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional

SourceType = Literal["blog", "ebook", "video", "web_news", "own_topic"]


@dataclass(frozen=True)
class Source:
    """One row from the `sources` table: a link with a type and a category."""

    source_type: SourceType
    category: str
    url: str
    industry: str
    auto_fetchable: bool = True
    id: Optional[int] = None


@dataclass
class Candidate:
    """A fetched blog article scored as a potential topic."""

    title: str
    url: str
    source_type: SourceType
    source_category: str
    origin_url: str
    published_at: Optional[datetime] = None
    summary: str = ""


@dataclass
class Topic:
    """One of the final top-N topics returned by the Research Agent."""

    rank: int
    topic_name: str
    caption: str
    short_brief: str
    source_type: SourceType
    source_link: str
    score: int
    industry: str
    is_own_topic: bool = False
    author_name: Optional[str] = None
    # Improved version only (empty / None for the current version). Not stored in the database: `source_link`
    # keeps the main source, and these are returned with the run and written to the run's output file.
    sources: list[dict] = field(default_factory=list)  # every item the topic was built from, main source first
    pillar: Optional[str] = None  # the Dynatech product pillar (Marketing rules)
    needs_review: bool = False  # borderline topic (Marketing rule 7): confirm before generating content
    review_reason: Optional[str] = None
    update_type: Optional[str] = None  # "major" or "minor" update (the model's label; see update_rules.py)
    update_reason: Optional[str] = None  # the model's one-line reason for that label


@dataclass
class SkippedSource:
    url: str
    category: str
    source_type: SourceType
    reason: str


@dataclass
class ResearchRunResult:
    industry: str
    ist_date: str
    status: Literal["ok", "partial", "failed", "in_progress"]
    topics: list[Topic] = field(default_factory=list)
    candidate_count: int = 0
    skipped_sources: list[SkippedSource] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    from_cache: bool = False
    used_web_search: bool = False
    # How many topics this run was asked for - a cache hit (no --refresh) only
    # reuses a prior run that asked for the same count, so "give me 5" never
    # silently returns a cached run of 10, or vice versa.
    topics_per_run: int = 10
    generated_at_utc: str = ""
    # "classic" (the current Research Agent) or "improved" (several sources per topic, Marketing rules).
    mode: str = "classic"
    # Improved version only: fetched items the Marketing rules kept away from the model, with the reason.
    excluded_items: list[dict] = field(default_factory=list)
    # Improved version only: topics the scope judge left out ({title, url, reason}). Returned with a fresh run and
    # written to its output file; not stored in the database.
    judged_out: list[dict] = field(default_factory=list)
    # Improved version only: topics left out because they are older than their update window ({title, url, reason}):
    # a major update older than 7 days. Returned with a fresh run and written to its output file; not stored.
    outside_window: list[dict] = field(default_factory=list)
    # Improved version only: topics left out because a topic already made covers the same announcement ({title, url,
    # reason}; topic_history.py). Returned with a fresh run and written to its output file; not stored.
    repeats: list[dict] = field(default_factory=list)
    # The step-by-step process log of the run that returned this result (backend/research_agent_logs/...); set on
    # every run, also when it returns today's cached result. Not stored in the database.
    log_file: str | None = None
