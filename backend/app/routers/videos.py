"""Videos: the Research Agent's video selection (YouTube videos and Shorts from the video sources, each with its
subtitles, transcript and a summary). Topics never come from videos; see research_agent/video_selection.py.

Like a research run, a video run is tracked as a `jobs` row and an `audit_log` entry and runs inside the request.
"""
from __future__ import annotations

import dataclasses
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_

from app.auth import CurrentUser, get_current_user
from app.db.models import AuditLog, Industry, Job
from app.db.models import Video as VideoRow
from app.db.session import get_session
from research_agent.config import load_config
from research_agent.video_selection import (
    DEFAULT_VIDEOS_PER_RUN,
    MAX_VIDEOS_PER_RUN,
    run_video_selection,
    video_item,
)

router = APIRouter(prefix="/videos", tags=["videos"])


@router.get("")
def list_videos(
    industry: str | None = None,
    kind: Literal["all", "video", "short"] = "all",
    search: str | None = None,
    limit: int = Query(12, ge=1, le=100),
    offset: int = Query(0, ge=0),
    _user: CurrentUser = Depends(get_current_user),
) -> dict:
    """Saved videos, newest upload first."""
    with get_session() as session:
        query = session.query(VideoRow).join(Industry, VideoRow.industry_id == Industry.id)
        if industry:
            query = query.filter(Industry.name == industry)
        if kind != "all":
            query = query.filter(VideoRow.is_short == (kind == "short"))
        if search:
            like = f"%{search}%"
            query = query.filter(or_(VideoRow.title.ilike(like), VideoRow.summary.ilike(like),
                                     VideoRow.channel.ilike(like)))
        total = query.count()
        rows = (
            query.order_by(VideoRow.published_at.desc().nullslast(), VideoRow.id.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return {"total": total, "items": [video_item(r) for r in rows]}


@router.post("/run")
def find_videos(
    industry: str,
    count: int = Query(
        DEFAULT_VIDEOS_PER_RUN,
        ge=1,
        le=MAX_VIDEOS_PER_RUN,
        description="How many new videos to read, summarise and save in this run.",
    ),
    current_user: CurrentUser = Depends(get_current_user),
) -> dict:
    with get_session() as session:
        industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
        job = Job(job_type="video_selection", industry_id=industry_row.id if industry_row else None, status="running")
        session.add(job)
        session.flush()
        job_id = job.id

    result = run_video_selection(load_config(), industry, count=count, user_id=current_user.id)

    with get_session() as session:
        job = session.get(Job, job_id)
        job.status = "failed" if result.status == "failed" else "succeeded"
        job.updated_at = datetime.now(tz=timezone.utc)
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="video_selection_run",
                entity_type="videos",
                entity_id=industry,
                details={
                    "status": result.status,
                    "requested": result.requested,
                    "saved": [v["video_id"] for v in result.videos],
                    "checked_count": result.checked_count,
                    "skipped_sources": len(result.skipped_sources),
                },
            )
        )

    return dataclasses.asdict(result)
