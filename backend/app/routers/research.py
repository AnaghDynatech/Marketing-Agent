"""Research Agent endpoints: trigger a run, read today's cached topics.

Every run is tracked as a `jobs` row (queued -> running -> succeeded/failed)
and an `audit_log` entry, per the architecture's data model - even though, for
now, the job is executed synchronously inside the request instead of by a
separate polling worker (that split is worth it once agents take long enough
to need one; the Research Agent finishes in well under a minute).
"""
from __future__ import annotations

import dataclasses
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from app.auth import CurrentUser, get_current_user
from app.db.models import AuditLog, Industry, Job
from app.db.session import get_session
from research_agent import cache
from research_agent.config import MAX_TOPICS_PER_RUN, MIN_TOPICS_PER_RUN, load_config
from research_agent.pipeline import run_research

router = APIRouter(prefix="/research", tags=["research"])


def _result_dict(result) -> dict:
    return dataclasses.asdict(result)


@router.post("/run")
def trigger_research(
    industry: str,
    refresh: bool = False,
    topics_per_run: int | None = Query(
        None,
        ge=MIN_TOPICS_PER_RUN,
        le=MAX_TOPICS_PER_RUN,
        description="How many topics to generate (e.g. 5, 10, 15). Defaults to the server config.",
    ),
    current_user: CurrentUser = Depends(get_current_user),
) -> dict:
    with get_session() as session:
        industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
        job = Job(
            job_type="research",
            industry_id=industry_row.id if industry_row else None,
            status="running",
        )
        session.add(job)
        session.flush()
        job_id = job.id

    config = load_config()
    try:
        result = run_research(config, industry, refresh=refresh, topics_per_run=topics_per_run)
    except Exception:  # an unexpected error, or stopped from the Assistant's chat: the job doesn't stay "running"
        with get_session() as session:
            job = session.get(Job, job_id)
            job.status = "failed"
            job.updated_at = datetime.now(tz=timezone.utc)
        raise

    with get_session() as session:
        job = session.get(Job, job_id)
        job.status = "succeeded" if result.status in ("ok", "partial", "in_progress") else "failed"
        job.updated_at = datetime.now(tz=timezone.utc)

        session.add(
            AuditLog(
                user_id=current_user.id,
                action="research_run",
                entity_type="research_run",
                entity_id=f"{industry}:{result.ist_date}",
                details={
                    "status": result.status,
                    "candidate_count": result.candidate_count,
                    "topic_count": len(result.topics),
                    "topics_per_run": result.topics_per_run,
                    "from_cache": result.from_cache,
                    "log_file": result.log_file,
                },
            )
        )

    return _result_dict(result)


@router.get("/topics")
def get_todays_topics(
    industry: str,
    topics_per_run: int | None = Query(
        None,
        ge=MIN_TOPICS_PER_RUN,
        le=MAX_TOPICS_PER_RUN,
        description="Only return a cached run that asked for this many topics. Omit to get the latest run regardless of count.",
    ),
) -> dict:
    config = load_config()
    ist_date = cache.ist_today()
    result = cache.load_cached_run(config, industry, ist_date, topics_per_run=topics_per_run)
    if result is None:
        raise HTTPException(
            status_code=404,
            detail=f"No research run yet today for industry '{industry}'. POST /research/run first.",
        )
    return _result_dict(result)
