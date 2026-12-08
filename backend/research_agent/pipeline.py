"""Orchestrates one Research Agent topic run: blog sources -> fetch -> rank -> cache.

Topics are made from blog sources only, in both versions (Marketing team's rule). YouTube videos and Shorts are used
only by the Video Agent (backend/video_agent); nothing else (eBooks, web search) becomes a topic. The improved
version also passes its topics through the scope judge (scope_judge/judge.py).

Mirrors the architecture: only one run per industry per IST day is allowed to actually research (others reuse the
Topic cache); a failed run falls back to the last good cached topics with a warning.
"""
from __future__ import annotations

import concurrent.futures
import contextlib
import hashlib
import logging
from datetime import datetime, timezone

from sqlalchemy import text

from app import notifier
from app.db.session import engine

from . import cache, file_output, improved
from .config import ResearchConfig
from .fetchers import fetch_blog_candidates
from .fetchers._http import FetchError
from .llm_client import LLMRankingError, ResearchLLM
from .models import Candidate, ResearchRunResult, SkippedSource, Topic
from .sources import load_sources

logger = logging.getLogger(__name__)


def _utcnow() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _advisory_lock_key(industry: str, ist_date: str) -> int:
    digest = hashlib.sha256(f"research:{industry.strip().lower()}:{ist_date}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


@contextlib.contextmanager
def _run_lock(config: ResearchConfig, industry: str, ist_date: str):
    """Postgres session-level advisory lock: only one process can actually
    research a given industry/day at a time; everyone else reuses the cache."""
    key = _advisory_lock_key(industry, ist_date)
    conn = engine.connect()
    try:
        acquired = conn.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": key}).scalar()
        yield bool(acquired)
        if acquired:
            conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
    finally:
        conn.close()


def _dedup_and_rank_recency(candidates: list[Candidate], limit: int) -> list[Candidate]:
    seen: dict[str, Candidate] = {}
    for c in candidates:
        seen.setdefault(c.url, c)
    ordered = sorted(
        seen.values(),
        key=lambda c: c.published_at or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    return ordered[:limit]


def source_entry(candidate: Candidate) -> dict:
    """How a topic's source is recorded (and shown in the Topics popup): source name, item title, link, date."""
    return {
        "source": candidate.source_category,
        "title": candidate.title,
        "url": candidate.url,
        "published": candidate.published_at.date().isoformat() if candidate.published_at else None,
        "is_primary": True,
    }


def _with_single_source(topic: dict, candidates_by_url: dict[str, Candidate]) -> dict:
    """A current-version topic rests on one blog article: record it like the improved version does."""
    if topic.get("sources"):
        return topic
    candidate = candidates_by_url.get(topic.get("source_link") or "")
    return {**topic, "sources": [source_entry(candidate)] if candidate is not None else []}


def topic_sources(sources: list) -> list:
    """The sources topics are made from: blog sources only (Marketing team's rule, both versions)."""
    return [s for s in sources if s.source_type == "blog"]


def _fetch_one(config: ResearchConfig, source) -> tuple[list[Candidate], SkippedSource | None]:
    try:
        items = fetch_blog_candidates(source, config.candidates_per_source, config.request_timeout_seconds)
        return items, None
    except FetchError as exc:
        logger.warning("Source unreadable (%s): %s", source.url, exc)
        return [], SkippedSource(
            url=source.url,
            category=source.category,
            source_type=source.source_type,
            reason=str(exc),
        )


def _fetch_all(config: ResearchConfig, sources) -> tuple[list[Candidate], list[SkippedSource]]:
    candidates: list[Candidate] = []
    skipped: list[SkippedSource] = []

    fetchable = []
    for source in sources:
        if not source.auto_fetchable:
            skipped.append(
                SkippedSource(
                    url=source.url,
                    category=source.category,
                    source_type=source.source_type,
                    reason="manual-only source (e.g. LinkedIn e-book page); not auto-fetched",
                )
            )
            continue
        fetchable.append(source)

    if not fetchable:
        return candidates, skipped

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(fetchable))) as pool:
        futures = {pool.submit(_fetch_one, config, s): s for s in fetchable}
        for future in concurrent.futures.as_completed(futures):
            items, skip = future.result()
            candidates.extend(items)
            if skip:
                skipped.append(skip)

    return candidates, skipped


def _failed_result(
    config: ResearchConfig,
    industry: str,
    ist_date: str,
    reason: str,
    candidate_count: int = 0,
    skipped: list[SkippedSource] | None = None,
    topics_per_run: int = 10,
    mode: str = "classic",
) -> ResearchRunResult:
    result = ResearchRunResult(
        industry=industry,
        ist_date=ist_date,
        status="failed",
        candidate_count=candidate_count,
        skipped_sources=skipped or [],
        warnings=[reason],
        topics_per_run=topics_per_run,
        generated_at_utc=_utcnow(),
        mode=mode,
    )
    last_good = cache.find_last_good_run(config, industry, ist_date, mode=mode)
    if last_good:
        last_good.warnings = last_good.warnings + [
            f"Today's run failed ({reason}); showing last good topics from {last_good.ist_date}."
        ]
        notifier.notify(
            "research_run_failed",
            subject=f"Research run failed for {industry} ({ist_date})",
            message=f"{reason}\n\nShowing last good topics from {last_good.ist_date}.",
        )
        return last_good
    notifier.notify(
        "research_run_failed",
        subject=f"Research run failed for {industry} ({ist_date})",
        message=reason,
    )
    cache.save_run(config, result)
    file_output.save_output(result)
    return result


def run_research(
    config: ResearchConfig,
    industry: str,
    refresh: bool = False,
    topics_per_run: int | None = None,
    mode: str = "classic",
) -> ResearchRunResult:
    """`topics_per_run` lets the caller ask for a different count than the
    server default (e.g. a user picking 5/10/15 in the UI). A cache hit (no
    `refresh`) only reuses a prior run that asked for this same count.

    `mode`: "classic" (the current Research Agent, unchanged) or "improved" (several sources per topic, the
    Marketing team's rules, equal scores kept; see improved.py). Each version only reuses its own cached runs."""
    if mode not in ("classic", "improved"):
        raise ValueError(f"Unknown research mode {mode!r}. Use classic or improved.")
    is_improved = mode == "improved"
    ist_date = cache.ist_today()
    requested_count = topics_per_run if topics_per_run and topics_per_run > 0 else config.topics_per_run

    if not refresh:
        cached = cache.load_cached_run(config, industry, ist_date, topics_per_run=requested_count, mode=mode)
        if cached:
            return cached

    with _run_lock(config, industry, ist_date) as acquired:
        if not acquired:
            return ResearchRunResult(
                industry=industry,
                ist_date=ist_date,
                status="in_progress",
                warnings=["Research is already running for this industry today; try again shortly."],
                topics_per_run=requested_count,
                generated_at_utc=_utcnow(),
            )

        # Another request may have finished the run while we waited for the lock.
        if not refresh:
            cached = cache.load_cached_run(config, industry, ist_date, topics_per_run=requested_count, mode=mode)
            if cached:
                return cached

        sources = topic_sources(load_sources(config, industry))
        if not sources:
            return _failed_result(
                config,
                industry,
                ist_date,
                f"No blog sources set up for industry '{industry}' yet. Topics are made from blog sources only.",
                topics_per_run=requested_count,
                mode=mode,
            )

        candidates, skipped = _fetch_all(config, sources)
        candidates = _dedup_and_rank_recency(candidates, config.max_candidates_to_llm)

        if not candidates:
            return _failed_result(
                config,
                industry,
                ist_date,
                "All blog sources were unreadable this run.",
                skipped=skipped,
                topics_per_run=requested_count,
                mode=mode,
            )

        cache.log_fetched_items(candidates, {s.url: s.id for s in sources if s.id is not None})

        previously_used = cache.get_previously_used_topic_links(industry)
        fresh_candidates = [c for c in candidates if c.url not in previously_used]
        if fresh_candidates:
            candidates = fresh_candidates

        excluded_items: list[dict] = []
        if is_improved:
            # Nothing the Marketing rules exclude reaches the model.
            candidates, excluded_items = improved.filter_items(candidates)
            if not candidates:
                return _failed_result(
                    config,
                    industry,
                    ist_date,
                    "Every fetched item was left out by the Marketing rules.",
                    skipped=skipped,
                    topics_per_run=requested_count,
                    mode=mode,
                )

        try:
            llm = ResearchLLM(config.azure)
            if is_improved:  # a few spare topics, so the ones the scope judge drops can be replaced
                ranked = improved.rank_topics(
                    llm, industry, candidates, requested_count + improved.JUDGE_SPARE_TOPICS
                )
            else:
                ranked = llm.rank_topics(industry, candidates, requested_count)
        except LLMRankingError as exc:
            return _failed_result(
                config,
                industry,
                ist_date,
                f"LLM ranking failed: {exc}",
                len(candidates),
                skipped,
                topics_per_run=requested_count,
                mode=mode,
            )

        if not ranked:
            return _failed_result(
                config,
                industry,
                ist_date,
                "LLM returned no valid topics.",
                len(candidates),
                skipped,
                topics_per_run=requested_count,
                mode=mode,
            )

        judged_out: list[dict] = []
        if is_improved:
            # The scope judge: an extra LLM check of every topic against Dynatech's scope; out-of-scope topics go.
            try:
                ranked, judged_out = improved.judge_topics(llm, ranked, candidates)
            except LLMRankingError as exc:
                return _failed_result(
                    config, industry, ist_date, f"The scope judge failed: {exc}", len(candidates), skipped,
                    topics_per_run=requested_count, mode=mode,
                )
            if not ranked:
                return _failed_result(
                    config, industry, ist_date, "The scope judge found no topic inside Dynatech's scope.",
                    len(candidates), skipped, topics_per_run=requested_count, mode=mode,
                )
            ranked = improved.select_top(ranked, requested_count)  # top N by score; equal scores are all kept
        else:
            ranked.sort(key=lambda r: r["score"], reverse=True)
            ranked = ranked[:requested_count]

        # No web-search fill: topics come from the blog sources only, so a short run stays short.
        warnings = []
        shortfall = requested_count - len(ranked)
        if shortfall > 0:
            warnings.append(
                f"The blog sources gave {len(ranked)} good topic(s), {shortfall} short of {requested_count}."
            )

        if is_improved:
            ranked = [improved.public_fields(r) for r in ranked]
        else:
            by_url = {c.url: c for c in candidates}
            ranked = [_with_single_source(r, by_url) for r in ranked]
        topics = [Topic(rank=i + 1, industry=industry, **r) for i, r in enumerate(ranked)]
        status = "ok" if len(topics) >= requested_count else "partial"

        result = ResearchRunResult(
            industry=industry,
            ist_date=ist_date,
            status=status,
            topics=topics,
            candidate_count=len(candidates),
            skipped_sources=skipped,
            warnings=warnings,
            topics_per_run=requested_count,
            generated_at_utc=_utcnow(),
            mode=mode,
            excluded_items=excluded_items,
            judged_out=judged_out,
        )
        cache.save_run(config, result)
        file_output.save_output(result)
        return result
