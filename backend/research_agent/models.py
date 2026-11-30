"""Data models shared across the Research Agent pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional

SourceType = Literal["blog", "ebook", "video", "web_news", "own_topic", "upload"]


@dataclass(frozen=True)
class Source:
    """One row from the `sources` table (imported from the xlsx, or uploaded directly).

    `url` is the universal "where to find it" field for every source type: an
    external URL for blog/video, or an internal storage path for an uploaded
    file - kept as one field so every source type shares the same shape.
    """

    source_type: SourceType
    category: str
    url: str
    industry: str
    note: Optional[str] = None
    auto_fetchable: bool = True
    id: Optional[int] = None
    original_filename: Optional[str] = None
    file_extension: Optional[str] = None


@dataclass
class Candidate:
    """A fetched item (blog post, video) scored as a potential topic."""

    title: str
    url: str
    source_type: SourceType
    source_category: str
    origin_url: str
    published_at: Optional[datetime] = None
    summary: str = ""
    transcript_excerpt: str = ""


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
