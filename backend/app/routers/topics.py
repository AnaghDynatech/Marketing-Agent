"""Own-topic submission: a user types their own topic, bypassing research
entirely, per the architecture's "Own topic" flow - saved straight into the
Topic cache, marked as an own topic and attributed to the logged-in user.
"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_

from app.auth import CurrentUser, get_current_user
from app.db.models import AuditLog, Industry
from app.db.models import ResearchRun as ResearchRunRow
from app.db.models import Source as SourceRow
from app.db.models import SourceItem as SourceItemRow
from app.db.models import Topic as TopicRow
from app.db.session import get_session
from app.topic_picks import picked_ids, set_picked
from research_agent.cache import (
    IST,
    TOPIC_SOURCES_ACTION,
    is_marked,
    stored_topic_details,
    topic_details_for_run,
)

router = APIRouter(prefix="/topics", tags=["topics"])


@router.get("")
def list_topics(
    industry: str | None = None,
    source_type: str | None = None,
    is_own_topic: bool | None = None,
    min_score: int | None = Query(None, ge=0, le=100),
    date_from: dt.date | None = None,
    date_to: dt.date | None = None,
    search: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict:
    with get_session() as session:
        query = (
            session.query(TopicRow, Industry.name, ResearchRunRow.ist_date)
            .join(Industry, TopicRow.industry_id == Industry.id)
            .outerjoin(ResearchRunRow, TopicRow.research_run_id == ResearchRunRow.id)
        )

        if industry:
            query = query.filter(Industry.name == industry)
        if source_type:
            query = query.filter(TopicRow.source_type == source_type)
        if is_own_topic is not None:
            query = query.filter(TopicRow.is_own_topic == is_own_topic)
        if min_score is not None:
            query = query.filter(TopicRow.score >= min_score)
        if search:
            like = f"%{search}%"
            query = query.filter(
                or_(TopicRow.topic_name.ilike(like), TopicRow.caption.ilike(like))
            )
        if date_from:
            start = dt.datetime.combine(date_from, dt.time.min).replace(tzinfo=IST)
            query = query.filter(TopicRow.created_at >= start)
        if date_to:
            end = dt.datetime.combine(date_to, dt.time.max).replace(tzinfo=IST)
            query = query.filter(TopicRow.created_at <= end)

        total = query.count()
        rows = (
            query.order_by(TopicRow.created_at.desc(), TopicRow.rank.asc())
            .offset(offset)
            .limit(limit)
            .all()
        )

        items = [_topic_item(row, industry_name, ist_date) for row, industry_name, ist_date in rows]
        return {"total": total, "items": items}


def _topic_item(row: TopicRow, industry_name: str, ist_date: dt.date | None) -> dict:
    return {
        "id": row.id,
        "research_run_id": row.research_run_id,
        "industry": industry_name,
        "ist_date": ist_date.isoformat() if ist_date else None,
        "rank": row.rank,
        "topic_name": row.topic_name,
        "caption": row.caption,
        "short_brief": row.short_brief,
        "source_type": row.source_type,
        "source_link": row.source_link,
        "score": row.score,
        "is_own_topic": row.is_own_topic,
        "author_name": row.author_name,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


# What to call a topic's single source when the fetch log does not name it.
_SOURCE_LABELS = {"web_news": "Web search", "own_topic": "Added by hand", "video": "YouTube", "blog": "Blog"}


def single_source(topic, item, category: str | None) -> dict:
    """The one source of a topic that has only its stored link (a user-typed topic, or one made by the earlier,
    removed version of the Research Agent): that link, with the article title and the source's name from the fetch
    log when the link was fetched by the Research Agent."""
    published = item.published_at.date().isoformat() if item is not None and item.published_at else None
    return {
        "source": category or _SOURCE_LABELS.get(topic.source_type, topic.source_type or "Source"),
        "title": (item.title if item is not None else None) or topic.source_link,
        "url": topic.source_link,
        "published": published,
        "is_primary": True,
    }


@router.get("/{topic_id}/sources")
def get_topic_sources(topic_id: int) -> dict:
    """Where a topic came from: the source(s) recorded when it was created (every article of a research topic, main
    one first; the one link of a user-typed topic) and its citations (which line of the caption and short brief is
    taken from which source; research_agent/citations.py). Topics created before sources were recorded fall back to
    what can still be found (the run's output file, or the topic's own link with its title from the fetch log);
    topics created before citations were recorded, and topics added by hand, have none."""
    with get_session() as session:
        topic = session.get(TopicRow, topic_id)
        if topic is None:
            raise HTTPException(status_code=404, detail="Topic not found.")
        sources, citations = topic_sources(session, topic)
        return {"topic_id": topic_id, "sources": sources, "citations": citations}


def topic_sources(session, topic) -> tuple[list[dict], list[dict]]:
    """(sources, citations) of a topic, as GET /topics/{id}/sources returns them; also what the Content agent reads
    and numbers for a post's citations (app/routers/content.py)."""
    run = session.get(ResearchRunRow, topic.research_run_id) if topic.research_run_id else None
    details = stored_topic_details(session, [topic.id]).get(topic.id)
    if details is None and run is not None and is_marked(run.warnings):
        industry = session.get(Industry, run.industry_id)
        details = topic_details_for_run(session, run, industry.name if industry else "").get(topic.id)
    if details and details.get("sources"):
        return list(details["sources"]), list(details.get("citations") or [])

    if not topic.source_link:
        return [], []
    item = session.query(SourceItemRow).filter_by(url=topic.source_link).one_or_none()
    source = session.get(SourceRow, item.source_id) if item is not None else None
    return [single_source(topic, item, source.category if source is not None else None)], []


@router.get("/own")
def list_own_topics(industry: str) -> list[dict]:
    with get_session() as session:
        industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
        if industry_row is None:
            return []
        rows = (
            session.query(TopicRow)
            .filter_by(industry_id=industry_row.id, is_own_topic=True)
            .order_by(TopicRow.created_at.desc())
            .all()
        )
        return [
            {
                "id": row.id,
                "topic_name": row.topic_name,
                "caption": row.caption,
                "short_brief": row.short_brief,
                "source_type": row.source_type,
                "source_link": row.source_link,
                "is_own_topic": row.is_own_topic,
                "author_name": row.author_name,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ]


class OwnTopicRequest(BaseModel):
    industry: str
    topic_name: str = Field(..., min_length=1)
    caption: str = Field(..., min_length=1)
    short_brief: str = Field(..., min_length=1)
    source_link: str | None = None


@router.post("/own")
def submit_own_topic(
    payload: OwnTopicRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    return add_own_topic(payload, current_user)


def add_own_topic(payload: OwnTopicRequest, current_user: CurrentUser, new_industry: bool = True) -> dict:
    """A topic added by hand, attributed to `current_user`: from the Topics page, or by the Assistant from files in a
    chat (agent/tools/posts.py), which may only use an industry that exists (`new_industry` False)."""
    topic_name = payload.topic_name.strip()
    if not topic_name:
        raise HTTPException(status_code=400, detail="topic_name cannot be empty.")

    caption = payload.caption.strip()
    short_brief = payload.short_brief.strip()
    if not caption:
        raise HTTPException(status_code=400, detail="caption cannot be empty.")
    if not short_brief:
        raise HTTPException(status_code=400, detail="short_brief cannot be empty.")

    with get_session() as session:
        industry_row = session.query(Industry).filter_by(name=payload.industry).one_or_none()
        if industry_row is None and not new_industry:
            names = ", ".join(name for (name,) in session.query(Industry.name).order_by(Industry.name))
            raise HTTPException(status_code=400, detail=f"There is no industry {payload.industry!r}. Industries: {names}.")
        if industry_row is None:
            industry_row = Industry(name=payload.industry)
            session.add(industry_row)
            session.flush()

        topic = TopicRow(
            research_run_id=None,
            industry_id=industry_row.id,
            rank=None,
            topic_name=topic_name,
            caption=caption,
            short_brief=short_brief,
            source_type="own_topic",
            source_link=payload.source_link or "",
            score=100,
            is_own_topic=True,
            created_by_id=current_user.id,
            author_name=current_user.name,
        )
        session.add(topic)
        session.flush()
        topic_id = topic.id
        if topic.source_link:  # the topic's source, recorded when it is created (like research-run topics)
            session.add(
                AuditLog(
                    user_id=current_user.id,
                    action=TOPIC_SOURCES_ACTION,
                    entity_type="topic",
                    entity_id=str(topic_id),
                    details={"sources": [single_source(topic, None, None)], "pillar": None,
                             "needs_review": False, "review_reason": None},
                )
            )

    return {
        "id": topic_id,
        "topic_name": topic_name,
        "caption": caption,
        "short_brief": short_brief,
        "source_type": "own_topic",
        "is_own_topic": True,
        "author_name": current_user.name,
    }


@router.get("/selected")
def list_selected(current_user: CurrentUser = Depends(get_current_user)) -> dict:
    """The ids of the topics the signed-in person selected, the latest first. Nobody sees another person's."""
    with get_session() as session:
        return {"topic_ids": picked_ids(session, current_user.id)}


class SelectRequest(BaseModel):
    selected: bool


@router.put("/{topic_id}/selected")
def select_topic(
    topic_id: int, payload: SelectRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """Select a topic, or take it off the signed-in person's selection."""
    with get_session() as session:
        if session.get(TopicRow, topic_id) is None:
            raise HTTPException(status_code=404, detail="Topic not found.")
        set_picked(session, current_user.id, [topic_id], payload.selected)
        return {"topic_ids": picked_ids(session, current_user.id)}


# Last, so that GET /topics/own and /topics/selected match their own routes first.
@router.get("/{topic_id}")
def get_topic(topic_id: int, current_user: CurrentUser = Depends(get_current_user)) -> dict:
    """One topic, shaped like the items of GET /topics (the Assistant's work panel shows the topic a chat is on)."""
    with get_session() as session:
        found = (
            session.query(TopicRow, Industry.name, ResearchRunRow.ist_date)
            .join(Industry, TopicRow.industry_id == Industry.id)
            .outerjoin(ResearchRunRow, TopicRow.research_run_id == ResearchRunRow.id)
            .filter(TopicRow.id == topic_id)
            .one_or_none()
        )
        if found is None:
            raise HTTPException(status_code=404, detail="Topic not found.")
        return _topic_item(*found)
