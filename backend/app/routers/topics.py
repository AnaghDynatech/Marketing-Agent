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
from app.db.models import Industry
from app.db.models import ResearchRun as ResearchRunRow
from app.db.models import Topic as TopicRow
from app.db.session import get_session
from research_agent.cache import IST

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

        items = [
            {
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
            for row, industry_name, ist_date in rows
        ]
        return {"total": total, "items": items}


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

    return {
        "id": topic_id,
        "topic_name": topic_name,
        "caption": caption,
        "short_brief": short_brief,
        "source_type": "own_topic",
        "is_own_topic": True,
        "author_name": current_user.name,
    }
