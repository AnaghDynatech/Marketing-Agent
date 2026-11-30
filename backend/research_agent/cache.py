"""The Topic cache: append-only, backed by `research_runs` / `topics`.

A day can have several runs (manual refreshes); each save creates a new row
rather than overwriting the previous one, so every attempt's topics stay in
the database. "Today's cached topics" means the *latest* row for a given
industry + IST calendar date, not the only one.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from app.db.models import Industry
from app.db.models import ResearchRun as ResearchRunRow
from app.db.models import SourceItem as SourceItemRow
from app.db.models import Topic as TopicRow
from app.db.models import VideoTranscript as VideoTranscriptRow
from app.db.session import get_session

from .config import ResearchConfig
from .fetchers import TranscriptResult, extract_video_id
from .models import Candidate, ResearchRunResult, SkippedSource, Topic

IST = timezone(timedelta(hours=5, minutes=30))


def ist_today() -> str:
    return datetime.now(tz=IST).date().isoformat()


def _get_or_create_industry_id(session, industry: str) -> int:
    row = session.query(Industry).filter_by(name=industry).one_or_none()
    if row is None:
        row = Industry(name=industry)
        session.add(row)
        session.flush()
    return row.id


def _row_to_result(run_row: ResearchRunRow, industry: str) -> ResearchRunResult:
    topics = [
        Topic(
            rank=t.rank or 0,
            topic_name=t.topic_name,
            caption=t.caption,
            short_brief=t.short_brief,
            source_type=t.source_type,  # type: ignore[arg-type]
            source_link=t.source_link,
            score=t.score,
            industry=industry,
        )
        for t in sorted(run_row.topics, key=lambda t: (t.rank is None, t.rank or 0))
    ]
    generated_at = (run_row.finished_at or run_row.started_at).isoformat()
    return ResearchRunResult(
        industry=industry,
        ist_date=run_row.ist_date.isoformat(),
        status=run_row.status,  # type: ignore[arg-type]
        topics=topics,
        candidate_count=run_row.candidate_count,
        skipped_sources=[SkippedSource(**s) for s in (run_row.skipped_sources or [])],
        warnings=list(run_row.warnings or []),
        used_web_search=run_row.used_web_search,
        topics_per_run=run_row.topics_per_run,
        generated_at_utc=generated_at,
    )


def load_cached_run(
    config: ResearchConfig, industry: str, ist_date: str, topics_per_run: int | None = None
) -> ResearchRunResult | None:
    """The latest run for this industry/date, if any - a day can have several
    (manual refreshes, or different requested topic counts); the most recent
    one is what "today's cache" means. When `topics_per_run` is given, only a
    run that asked for that same count counts as a cache hit - a request for
    5 topics never silently returns a cached run of 10, or vice versa."""
    with get_session() as session:
        industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
        if industry_row is None:
            return None
        conditions = [
            ResearchRunRow.industry_id == industry_row.id,
            ResearchRunRow.ist_date == date.fromisoformat(ist_date),
        ]
        if topics_per_run is not None:
            conditions.append(ResearchRunRow.topics_per_run == topics_per_run)
        run_row = session.scalars(
            select(ResearchRunRow)
            .where(*conditions)
            .order_by(ResearchRunRow.started_at.desc())
            .limit(1)
        ).one_or_none()
        if run_row is None or run_row.status not in ("ok", "partial"):
            return None
        result = _row_to_result(run_row, industry)
        result.from_cache = True
        return result


def save_run(config: ResearchConfig, result: ResearchRunResult) -> None:
    """Always inserts a new run (and its topics) - never overwrites a
    previous one, so every attempt's results stay in the database."""
    with get_session() as session:
        industry_id = _get_or_create_industry_id(session, result.industry)

        run_row = ResearchRunRow(
            industry_id=industry_id,
            ist_date=date.fromisoformat(result.ist_date),
            status=result.status,
            candidate_count=result.candidate_count,
            warnings=list(result.warnings),
            skipped_sources=[
                {"url": s.url, "category": s.category, "source_type": s.source_type, "reason": s.reason}
                for s in result.skipped_sources
            ],
            used_web_search=result.used_web_search,
            topics_per_run=result.topics_per_run,
            finished_at=datetime.now(tz=timezone.utc),
        )
        session.add(run_row)
        session.flush()

        for t in result.topics:
            session.add(
                TopicRow(
                    research_run_id=run_row.id,
                    industry_id=industry_id,
                    rank=t.rank,
                    topic_name=t.topic_name,
                    caption=t.caption,
                    short_brief=t.short_brief,
                    source_type=t.source_type,
                    source_link=t.source_link,
                    score=t.score,
                )
            )


def get_previously_used_topic_links(industry: str) -> set[str]:
    """Source links already presented as a topic on an earlier day, so we can
    avoid repeating the exact same item across days."""
    with get_session() as session:
        industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
        if industry_row is None:
            return set()
        rows = session.query(TopicRow.source_link).filter_by(industry_id=industry_row.id).all()
        return {r[0] for r in rows}


def log_fetched_items(candidates: list[Candidate], source_id_by_url: dict[str, int]) -> None:
    """Records fetched items in `source_items` (the architecture's fetch log),
    so repeats are tracked even for items that weren't chosen as a topic."""
    if not candidates:
        return
    with get_session() as session:
        existing = {
            u
            for (u,) in session.query(SourceItemRow.url)
            .filter(SourceItemRow.url.in_([c.url for c in candidates]))
            .all()
        }
        for c in candidates:
            if c.url in existing:
                continue
            source_id = source_id_by_url.get(c.origin_url)
            if source_id is None:
                continue
            session.add(
                SourceItemRow(
                    source_id=source_id,
                    url=c.url,
                    title=c.title,
                    published_at=c.published_at,
                )
            )
            existing.add(c.url)


def get_cached_transcript(video_url: str) -> TranscriptResult | None:
    """None means we've never resolved this video's transcript status yet -
    the caller should fetch it. A result (available or not) means it's
    already known and must not be re-fetched."""
    with get_session() as session:
        row = session.query(VideoTranscriptRow).filter_by(video_url=video_url).one_or_none()
        if row is None:
            return None
        return TranscriptResult(
            available=row.has_transcript,
            text=row.transcript_text or "",
            language=row.transcript_language,
            duration_seconds=row.duration_seconds,
        )


def save_transcript(video_url: str, result: TranscriptResult) -> None:
    with get_session() as session:
        row = session.query(VideoTranscriptRow).filter_by(video_url=video_url).one_or_none()
        if row is None:
            row = VideoTranscriptRow(video_url=video_url, video_id=extract_video_id(video_url))
            session.add(row)
        row.has_transcript = result.available
        row.transcript_text = result.text or None
        row.transcript_language = result.language
        row.duration_seconds = result.duration_seconds
        row.fetched_at = datetime.now(tz=timezone.utc)


def find_last_good_run(config: ResearchConfig, industry: str, before_date: str) -> ResearchRunResult | None:
    """Most recent prior successful run for this industry, used when today's run fails."""
    with get_session() as session:
        industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
        if industry_row is None:
            return None
        run_row = session.scalars(
            select(ResearchRunRow)
            .where(
                ResearchRunRow.industry_id == industry_row.id,
                ResearchRunRow.ist_date < date.fromisoformat(before_date),
                ResearchRunRow.status.in_(["ok", "partial"]),
            )
            .order_by(ResearchRunRow.ist_date.desc(), ResearchRunRow.started_at.desc())
            .limit(1)
        ).one_or_none()
        if run_row is None or not run_row.topics:
            return None
        result = _row_to_result(run_row, industry)
        result.from_cache = True
        return result
