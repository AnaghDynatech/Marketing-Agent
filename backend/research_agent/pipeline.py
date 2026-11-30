"""Orchestrates one Research Agent run: sources -> fetch -> rank -> cache.

Mirrors the architecture: fixed sources are read first; only one run per
industry per IST day is allowed to actually research (others reuse the Topic
cache); a failed run falls back to the last good cached topics with a warning.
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

from . import cache, file_output
from .config import ResearchConfig
from .fetchers import fetch_blog_candidates, fetch_file_candidate, fetch_transcript, fetch_video_candidates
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


def _fetch_one(config: ResearchConfig, source) -> tuple[list[Candidate], SkippedSource | None]:
    try:
        if source.source_type == "blog":
            items = fetch_blog_candidates(
                source, config.candidates_per_source, config.request_timeout_seconds
            )
        elif source.source_type == "video":
            items = fetch_video_candidates(
                source, config.candidates_per_source, config.request_timeout_seconds
            )
        elif source.source_type == "upload":
            items = fetch_file_candidate(source)
        else:
            return [], None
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


def _enrich_one_transcript(config: ResearchConfig, candidate: Candidate) -> None:
    cached = cache.get_cached_transcript(candidate.url)
    if cached is not None:
        if cached.available and cached.text:
            candidate.transcript_excerpt = cached.text[: config.transcript_excerpt_chars]
        return

    try:
        result = fetch_transcript(candidate.url)
    except FetchError as exc:
        # Environmental problem with this attempt (blocked, timeout, parsing
        # change) - not a fact about the video, so nothing is cached and
        # it's simply retried on a later run.
        logger.warning("Transcript fetch failed for %s (will retry later): %s", candidate.url, exc)
        return

    cache.save_transcript(candidate.url, result)
    if result.available and result.text:
        candidate.transcript_excerpt = result.text[: config.transcript_excerpt_chars]


def _enrich_video_transcripts(config: ResearchConfig, candidates: list[Candidate]) -> None:
    """Fetches (or reuses a cached) transcript for every video candidate, so
    ranking/caption-writing can be grounded in real spoken content instead of
    just the thin RSS description. Mutates each Candidate in place."""
    video_candidates = [c for c in candidates if c.source_type == "video"]
    if not video_candidates:
        return
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(video_candidates))) as pool:
        list(pool.map(lambda c: _enrich_one_transcript(config, c), video_candidates))


def _failed_result(
    config: ResearchConfig,
    industry: str,
    ist_date: str,
    reason: str,
    candidate_count: int = 0,
    skipped: list[SkippedSource] | None = None,
    topics_per_run: int = 10,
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
    )
    last_good = cache.find_last_good_run(config, industry, ist_date)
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
) -> ResearchRunResult:
    """`topics_per_run` lets the caller ask for a different count than the
    server default (e.g. a user picking 5/10/15 in the UI). A cache hit (no
    `refresh`) only reuses a prior run that asked for this same count."""
    ist_date = cache.ist_today()
    requested_count = topics_per_run if topics_per_run and topics_per_run > 0 else config.topics_per_run

    if not refresh:
        cached = cache.load_cached_run(config, industry, ist_date, topics_per_run=requested_count)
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
            cached = cache.load_cached_run(config, industry, ist_date, topics_per_run=requested_count)
            if cached:
                return cached

        sources = load_sources(config, industry)
        if not sources:
            return _failed_result(
                config,
                industry,
                ist_date,
                f"No sources configured for industry '{industry}' yet.",
                topics_per_run=requested_count,
            )

        candidates, skipped = _fetch_all(config, sources)
        candidates = _dedup_and_rank_recency(candidates, config.max_candidates_to_llm)

        if not candidates:
            return _failed_result(
                config,
                industry,
                ist_date,
                "All fixed sources were unreadable this run; web search fallback is disabled.",
                skipped=skipped,
                topics_per_run=requested_count,
            )

        cache.log_fetched_items(candidates, {s.url: s.id for s in sources if s.id is not None})

        previously_used = cache.get_previously_used_topic_links(industry)
        fresh_candidates = [c for c in candidates if c.url not in previously_used]
        if fresh_candidates:
            candidates = fresh_candidates

        _enrich_video_transcripts(config, candidates)

        try:
            llm = ResearchLLM(config.azure)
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
            )

        ranked.sort(key=lambda r: r["score"], reverse=True)
        ranked = ranked[:requested_count]

        warnings = []
        used_web_search = False
        shortfall = requested_count - len(ranked)
        if shortfall > 0:
            fixed_count = len(ranked)
            already_covered = [r["source_link"] for r in ranked] + [c.url for c in candidates]
            web_topics = llm.find_web_topics(industry, shortfall, already_covered)
            if web_topics:
                used_web_search = True
                ranked.extend(web_topics)
                ranked.sort(key=lambda r: r["score"], reverse=True)
            still_short = requested_count - len(ranked)
            if still_short > 0:
                warnings.append(
                    f"Fixed sources gave {fixed_count} good topic(s); web search added "
                    f"{len(web_topics)} more, still {still_short} short of {requested_count}."
                )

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
            used_web_search=used_web_search,
            topics_per_run=requested_count,
            generated_at_utc=_utcnow(),
        )
        cache.save_run(config, result)
        file_output.save_output(result)
        return result
