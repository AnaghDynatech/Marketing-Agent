"""The Topic cache: append-only, backed by `research_runs` / `topics`.

A day can have several runs (manual refreshes); each save creates a new row
rather than overwriting the previous one, so every attempt's topics stay in
the database. "Today's cached topics" means the *latest* row for a given
industry + IST calendar date, not the only one.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import String, cast, select

from app.db.models import AuditLog, Industry
from app.db.models import ResearchRun as ResearchRunRow
from app.db.models import SourceItem as SourceItemRow
from app.db.models import Topic as TopicRow
from app.db.session import get_session

from . import dates, file_output, topic_history
from .config import ResearchConfig
from .models import Candidate, ResearchRunResult, SkippedSource, Topic

IST = timezone(timedelta(hours=5, minutes=30))


def ist_today() -> str:
    return datetime.now(tz=IST).date().isoformat()


# Every run of the Research Agent keeps this note in its stored `warnings` list (it is removed again when the run is
# read, so nobody sees it). Runs without it were made by an earlier version of the Research Agent, now removed: they
# stay in the database (their topics are still listed and still count as topics already made), but today's cache and
# the last-good fallback never return them. The text stays as it is, so the runs saved before keep matching.
IMPROVED_RUN_MARKER = "Made by the improved Research Agent version."


def stored_warnings(result: ResearchRunResult) -> list[str]:
    return list(result.warnings) + [IMPROVED_RUN_MARKER]


def is_marked(warnings: list[str] | None) -> bool:
    """Whether a stored run was made by this version of the Research Agent (not the earlier, removed one)."""
    return IMPROVED_RUN_MARKER in (warnings or [])


def visible_warnings(warnings: list[str] | None) -> list[str]:
    """A stored run's warnings without the marker."""
    return [w for w in warnings or [] if w != IMPROVED_RUN_MARKER]


# The source(s) of every topic created by a research run or added by hand, its citations (which line is taken from
# where), and its pillar / review flag, are kept in the existing audit_log table when the topic is created: one record
# per topic, action "topic_sources", entity "topic" / the topic id. (Records made before 14 Dec 2026 have no citations
# and may also hold a major/minor label, which is no longer read.)
TOPIC_SOURCES_ACTION = "topic_sources"
DETAIL_KEYS = ("sources", "citations", "pillar", "needs_review", "review_reason")


# A topic saved before 14 Dec 2026 could be flagged for review only because its major/minor label was unclear. That
# rule is gone, so the part of a stored review reason it added is dropped when the topic is read (the database keeps it).
_REMOVED_REVIEW_RULE = "Major or minor update is unclear"


def _review(details: dict) -> tuple[bool, str | None]:
    """(needs review, reason) of a stored topic, without the removed major/minor rule's part."""
    reason = details.get("review_reason")
    if reason and _REMOVED_REVIEW_RULE in reason:
        reason = reason.split(_REMOVED_REVIEW_RULE)[0].strip() or None
    return bool(details.get("needs_review")) and reason is not None, reason


def _topic_details(t: Topic) -> dict:
    return {"sources": t.sources, "citations": t.citations, "pillar": t.pillar, "needs_review": t.needs_review,
            "review_reason": t.review_reason}


def stored_topic_details(session, topic_ids: list[int]) -> dict[int, dict]:
    """topic id -> {sources, citations, pillar, needs_review, review_reason} for the topics that have them (older
    records lack the newer keys: topics saved before 14 Dec 2026 have no citations)."""
    if not topic_ids:
        return {}
    rows = (
        session.query(AuditLog.entity_id, AuditLog.details)
        .filter(
            AuditLog.action == TOPIC_SOURCES_ACTION,
            AuditLog.entity_type == "topic",
            AuditLog.entity_id.in_([str(i) for i in topic_ids]),
        )
        .order_by(AuditLog.id)
        .all()
    )
    return {int(entity_id): dict(details or {}) for entity_id, details in rows}  # the latest record wins


def details_from_output_file(run_row: ResearchRunRow, industry: str, topic_rows: list) -> dict[int, dict]:
    """For runs saved before their sources were kept in audit_log: read them from the run's output file, matching
    each topic by its name and main link (anything that does not match is simply left out)."""
    saved = file_output.read_early_output(industry, run_row.ist_date.isoformat(), run_row.topics_per_run)
    if not saved:
        return {}
    by_key = {(t.get("topic_name"), t.get("source_link")): t for t in saved.get("topics", [])}
    out = {}
    for row in topic_rows:
        match = by_key.get((row.topic_name, row.source_link))
        if match and match.get("sources"):
            out[row.id] = {k: match.get(k) for k in DETAIL_KEYS}
    return out


def topic_details_for_run(session, run_row: ResearchRunRow, industry: str) -> dict[int, dict]:
    """The stored details of a run's topics from audit_log; for runs of this version made before their sources were
    recorded there, from the run's output file."""
    rows = list(run_row.topics)
    details = stored_topic_details(session, [t.id for t in rows])
    missing = [t for t in rows if t.id not in details]
    if missing and is_marked(run_row.warnings):
        details.update(details_from_output_file(run_row, industry, missing))
    return details


def _made_by_this_version():
    """The SQL condition for runs made by this version of the Research Agent (see IMPROVED_RUN_MARKER)."""
    return cast(ResearchRunRow.warnings, String).contains(IMPROVED_RUN_MARKER)


def _get_or_create_industry_id(session, industry: str) -> int:
    row = session.query(Industry).filter_by(name=industry).one_or_none()
    if row is None:
        row = Industry(name=industry)
        session.add(row)
        session.flush()
    return row.id


def _row_to_result(run_row: ResearchRunRow, industry: str, details: dict[int, dict] | None = None) -> ResearchRunResult:
    details = details or {}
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
            sources=list(details.get(t.id, {}).get("sources") or []),
            citations=list(details.get(t.id, {}).get("citations") or []),
            pillar=details.get(t.id, {}).get("pillar"),
            needs_review=_review(details.get(t.id, {}))[0],
            review_reason=_review(details.get(t.id, {}))[1],
            id=t.id,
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
        warnings=visible_warnings(run_row.warnings),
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
            _made_by_this_version(),  # never a run of the earlier, removed version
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
        details = topic_details_for_run(session, run_row, industry)
        result = _row_to_result(run_row, industry, details)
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
            warnings=stored_warnings(result),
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
            topic_row = TopicRow(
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
            session.add(topic_row)
            session.flush()  # the topic id, for the result and for its sources record
            t.id = topic_row.id
            if t.sources:  # the topic's source(s), recorded when it is created
                session.add(
                    AuditLog(
                        action=TOPIC_SOURCES_ACTION,
                        entity_type="topic",
                        entity_id=str(topic_row.id),
                        details=_topic_details(t),
                    )
                )


def recent_topic_history(industry: str, days: int, limit: int = 500) -> list[dict]:
    """Every topic made for this industry in the last `days` days (counted back in whole IST days from today, like the
    article age limit), newest first, as topic_history entries (not numbered yet, so not cut to the newest
    `topic_history_max` yet): by every run and refresh (also the runs of the earlier, removed version), and the topics added by hand. A
    topic whose post was deleted or rejected stays: the app never deletes a topic. The model is shown them so it never
    makes one again and can tell a new update from one already known.

    The day a topic's news came out is the earliest publish date stored with its sources. A topic saved before its
    sources were stored gets the fetch log's date and title of its main link instead."""
    since = dates.window_start(dates.ist_day(datetime.now(tz=timezone.utc)), days)
    with get_session() as session:
        industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
        if industry_row is None:
            return []
        rows = (
            session.query(TopicRow)
            .filter(TopicRow.industry_id == industry_row.id, TopicRow.created_at >= since)
            .order_by(TopicRow.created_at.desc(), TopicRow.id.desc())
            .limit(limit)
            .all()
        )
        details = stored_topic_details(session, [r.id for r in rows])

        def has_dates(topic_id: int) -> bool:
            return any(isinstance(s, dict) and s.get("published") for s in details.get(topic_id, {}).get("sources") or [])

        missing = {r.source_link for r in rows if r.source_link and not has_dates(r.id)}
        logged = {
            url: (title, published)
            for url, title, published in session.query(SourceItemRow.url, SourceItemRow.title, SourceItemRow.published_at)
            .filter(SourceItemRow.url.in_(missing))
            .all()
        } if missing else {}
        return [
            topic_history.saved_entry(r.topic_name, r.short_brief, r.created_at, r.source_link, r.is_own_topic,
                                      details.get(r.id), logged.get(r.source_link))
            for r in rows
        ]


def get_previously_used_topic_links(industry: str) -> set[str]:
    """Links of every article a saved topic already uses, so no article becomes a topic twice: each topic's main
    article (topics.source_link) and, for topics built from several articles, the supporting ones too (kept in
    audit_log with the topic). Only topics that still exist count: deleting a topic frees its articles."""
    with get_session() as session:
        industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
        if industry_row is None:
            return set()
        rows = session.query(TopicRow.id, TopicRow.source_link).filter_by(industry_id=industry_row.id).all()
        links = {link for _, link in rows if link}
        for details in stored_topic_details(session, [topic_id for topic_id, _ in rows]).values():
            for source in details.get("sources") or []:
                if isinstance(source, dict) and source.get("url"):
                    links.add(source["url"])
        return links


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
                _made_by_this_version(),
            )
            .order_by(ResearchRunRow.ist_date.desc(), ResearchRunRow.started_at.desc())
            .limit(1)
        ).one_or_none()
        if run_row is None or not run_row.topics:
            return None
        details = topic_details_for_run(session, run_row, industry)
        result = _row_to_result(run_row, industry, details)
        result.from_cache = True
        return result
