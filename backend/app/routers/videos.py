"""Video Agent: the regular YouTube videos (never Shorts) it kept (3 minutes or shorter, inside Dynatech's scope)
and the button that runs it. Topics never come from videos; see video_agent/agent.py.

Like a research run, a Video Agent run is tracked as a `jobs` row and an `audit_log` entry and runs inside the request.

Save downloads a kept video from YouTube in its highest resolution, in the background (app/video_saves.py), into the
app's file storage, recorded in `saved_videos`, and reads its transcript. A saved video plays in the app (Preview)
through a short-lived link. In the Preview, AI writes its LinkedIn caption from the transcript (app/video_captions.py);
the person edits it and sends it for approval: Marketing, then the Director (app/video_reviews.py,
app/routers/video_reviews.py). Once the Director approved, anyone can post it on LinkedIn from the app (publish: the
upload runs in the background, app/linkedin_video_posting.py) or schedule it (the app posts it at that IST time:
app/scheduler.py), as for approved posts; or post it by hand: download the MP4, post it there with the approved caption
and confirm it here (mark-posted). A Marketing Head, Director or Admin can take it off LinkedIn again
(remove-from-linkedin), and only they can delete a saved video that is on LinkedIn (it is deleted there first).
Approved videos are listed on the Approved page too (GET /videos/approved).
"""
from __future__ import annotations

import dataclasses
import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, not_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from app import linkedin, video_captions, video_saves
from app import linkedin_video_posting as video_posting
from app import video_reviews as reviews
from app.auth import CurrentUser, get_current_user, get_signed_in_user_id, require_roles
from app.db.models import AuditLog, Industry, Job, SavedVideo, User, VideoPostAttempt, VideoReview
from app.db.models import Video as VideoRow
from app.db.session import get_session
from app.storage import resolve_saved_video_path
from app.video_saves import FAILED, READY, SAVING
from app.linkedin_posting import PublishRefused
from app.workflow import ATTEMPT_SENDING, LINKEDIN_REMOVE_ROLES, STAGE_DIRECTOR, parse_ist_schedule
from research_agent.config import load_config
from video_agent.agent import DEFAULT_VIDEOS_PER_RUN, MAX_VIDEOS_PER_RUN, run_video_agent, video_item

router = APIRouter(prefix="/videos", tags=["videos"])

_UNSAFE_IN_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
NOT_KEPT = "This video isn't in the kept videos any more."
NO_SAVED_VIDEO = "This saved video doesn't exist any more."


class WriteCaptionRequest(BaseModel):
    # What the person wants, in their words ("focus on cost", "make the first line shorter").
    request: str | None = Field(None, max_length=1000)
    # The caption as they see it now, with edits not saved yet; without it, the newest one is changed.
    current: str | None = Field(None, max_length=10_000)


class SaveCaptionRequest(BaseModel):
    text: str = Field(max_length=10_000)


class MarkVideoPostedRequest(BaseModel):
    post_url: str | None = None


class ScheduleVideoRequest(BaseModel):
    scheduled_at_ist: str  # "2026-12-22 10:00", IST


class DeleteSavedVideosRequest(BaseModel):
    ids: list[int]


class PublishVideoRequest(BaseModel):
    # True after a try LinkedIn didn't confirm, once someone checked LinkedIn and the video isn't there.
    confirm_not_posted: bool = False


class RemoveVideoRequest(BaseModel):
    # The video was posted by hand and the app knows no ID to delete it by: only move it back to Ready to post.
    app_only: bool = False


# The Saved videos page's states (app/video_reviews.py saved_state): a saved file is a draft, in review (Marketing or
# Director), ready to post (the Director approved), scheduled or posted; a file not saved is saving or failed.
SAVED_STATES = (reviews.DRAFT, reviews.IN_REVIEW, reviews.READY_TO_POST, reviews.SCHEDULED, reviews.POSTED, SAVING,
                FAILED)


def _with_latest_review(query):
    """The query with each saved video's newest review row joined (None for a video never sent), and that row's
    alias."""
    newest = (
        select(func.max(VideoReview.id).label("review_id"), VideoReview.saved_video_id.label("saved_video_id"))
        .group_by(VideoReview.saved_video_id)
        .subquery()
    )
    latest = aliased(VideoReview)
    query = query.outerjoin(newest, newest.c.saved_video_id == SavedVideo.id).outerjoin(
        latest, latest.id == newest.c.review_id
    )
    return query, latest


def _state_filter(state: str, latest):
    """SQL for one of SAVED_STATES, matching app/video_reviews.py review_stage and saved_state."""
    if state in (SAVING, FAILED):
        return SavedVideo.status == state
    if state == reviews.POSTED:
        return and_(SavedVideo.status == READY, SavedVideo.posted_at.is_not(None))
    not_posted = and_(SavedVideo.status == READY, SavedVideo.posted_at.is_(None))
    pending = latest.status == reviews.PENDING
    approved = and_(latest.status == reviews.APPROVED, latest.stage == STAGE_DIRECTOR)
    if state == reviews.IN_REVIEW:
        return and_(not_posted, pending)
    if state == reviews.READY_TO_POST:
        return and_(not_posted, approved, SavedVideo.scheduled_for.is_(None))
    if state == reviews.SCHEDULED:
        return and_(not_posted, approved, SavedVideo.scheduled_for.is_not(None))
    return and_(not_posted, or_(latest.id.is_(None), and_(not_(pending), not_(approved))))  # draft


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _items(session, rows: list[VideoRow]) -> list[dict]:
    """Videos as the Video Agent page lists them, each with its saved copy (None until someone saves it)."""
    ids = [r.id for r in rows]
    saved = {s.video_id: s for s in session.query(SavedVideo).filter(SavedVideo.video_id.in_(ids))} if ids else {}
    user_ids = {uid for s in saved.values() for uid in (s.saved_by_id, s.posted_by_id, s.scheduled_by_id) if uid}
    names = dict(session.query(User.id, User.name).filter(User.id.in_(user_ids)).all()) if user_ids else {}
    latest = reviews.latest_reviews(session, [s.id for s in saved.values()])
    attempts = video_posting.latest_attempts(session, [s.id for s in saved.values()])
    linkedin_set_up = linkedin.linkedin_settings() is not None

    def saved_item(s: SavedVideo | None, duration: int | None) -> dict | None:
        if s is None:
            return None
        stage = reviews.stage_of(s, latest.get(s.id))
        return {
            "id": s.id,
            "status": s.status,
            "poster_url": video_saves.poster_link(s.id, s.file_link, duration) if s.status == READY else None,
            "progress": (video_saves.progress(s.id) or video_saves.waiting_progress()) if s.status == SAVING else None,
            "error": s.error if s.status == FAILED else None,
            "file_size": s.file_size,
            "resolution": s.resolution,
            "saved_at": _iso(s.saved_at),
            "saved_by": names.get(s.saved_by_id),
            "posted_at": _iso(s.posted_at),
            "posted_by": names.get(s.posted_by_id),
            "post_url": s.post_url,
            # When it is scheduled to be posted, while it is: once posted, posted_at says when.
            "scheduled_for": _iso(s.scheduled_for) if stage == reviews.SCHEDULED else None,
            "scheduled_by": names.get(s.scheduled_by_id) if stage == reviews.SCHEDULED else None,
            # At its scheduled time the app posts it on LinkedIn by itself (LinkedIn is set up); otherwise the time
            # only brings a reminder.
            "auto_publish": bool(stage == reviews.SCHEDULED and s.scheduled_by_id and linkedin_set_up),
            # The app's latest try at posting it on LinkedIn: state Sending | Posted | Rejected | Unknown, with step
            # (upload | processing | post) while Sending and LinkedIn's message when it didn't post it.
            "publish_attempt": video_posting.attempt_view(attempts.get(s.id)),
            # Remove from LinkedIn can delete it there too (the app knows its ID); otherwise it was posted by hand
            # and only moves back to Ready to post.
            "removable_on_linkedin": (
                s.posted_at is not None and linkedin.deletable_urn(s.platform_post_id, s.post_url) is not None
            ),
            # draft | marketing_review | director_review | ready_to_post | scheduled | posted (app/video_reviews.py)
            "review_stage": stage,
            "changes_requested": reviews.changes_requested(stage, latest.get(s.id)),
        }

    return [{**video_item(r), "saved": saved_item(saved.get(r.id), r.duration_seconds)} for r in rows]


@router.get("")
def list_videos(
    industry: str | None = None,
    search: str | None = None,
    state: str | None = Query(
        None, pattern="^(saved|posted)$", description="saved: saved or still saving (posted or not); posted"
    ),
    limit: int = Query(12, ge=1, le=100),
    offset: int = Query(0, ge=0),
    _user: CurrentUser = Depends(get_current_user),
) -> dict:
    """Kept videos, newest upload first."""
    with get_session() as session:
        query = session.query(VideoRow).join(Industry, VideoRow.industry_id == Industry.id)
        if industry:
            query = query.filter(Industry.name == industry)
        if search:
            like = f"%{search}%"
            query = query.filter(or_(VideoRow.title.ilike(like), VideoRow.description.ilike(like),
                                     VideoRow.channel.ilike(like)))
        if state:
            query = query.join(SavedVideo, SavedVideo.video_id == VideoRow.id)
            if state == "posted":
                query = query.filter(SavedVideo.posted_at.is_not(None))
            else:
                query = query.filter(SavedVideo.status != FAILED)
        total = query.count()
        rows = (
            query.order_by(VideoRow.published_at.desc().nullslast(), VideoRow.id.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return {"total": total, "items": _items(session, rows)}


@router.get("/lookup")
def lookup_videos(
    ids: list[int] = Query([]),
    saved_ids: list[int] = Query([], description="saved video ids, such as a notification's link names"),
    _user: CurrentUser = Depends(get_current_user),
) -> dict:
    """These kept videos (ids) or saved videos (saved_ids) as the page lists them: the page asks once a save stops
    running, to show how it ended, and to open a saved video's Preview from a notification's link."""
    with get_session() as session:
        query = session.query(VideoRow)
        if saved_ids:
            query = query.outerjoin(SavedVideo, SavedVideo.video_id == VideoRow.id)
            rows = query.filter(or_(VideoRow.id.in_(ids[:100]), SavedVideo.id.in_(saved_ids[:100]))).all()
        else:
            rows = query.filter(VideoRow.id.in_(ids[:100])).all()
        return {"items": _items(session, rows)}


@router.get("/saved/progress")
def saved_videos_progress(ids: list[int] = Query(...), _user_id: int = Depends(get_signed_in_user_id)) -> dict:
    """How far these saves (saved video ids) have got, from this server's memory without touching the database, so the
    page can ask about every second while a save runs. running false: no save of it runs any more: it's done (progress
    stage done, 100%) or it failed (progress null); the page then reads the video again from /lookup."""
    return {
        "items": [
            {"id": saved_id, "running": video_saves.is_running(saved_id), "progress": video_saves.progress(saved_id)}
            for saved_id in ids[:100]
        ]
    }


@router.post("/run")
def run_agent(
    industry: str,
    count: int = Query(
        DEFAULT_VIDEOS_PER_RUN,
        ge=1,
        le=MAX_VIDEOS_PER_RUN,
        description="How many new videos to keep in this run.",
    ),
    current_user: CurrentUser = Depends(get_current_user),
) -> dict:
    with get_session() as session:
        industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
        job = Job(job_type="video_agent", industry_id=industry_row.id if industry_row else None, status="running")
        session.add(job)
        session.flush()
        job_id = job.id

    try:
        result = run_video_agent(load_config(), industry, count=count, user_id=current_user.id)
    except Exception:  # an unexpected error: the job doesn't stay "running"
        with get_session() as session:
            job = session.get(Job, job_id)
            job.status = "failed"
            job.updated_at = datetime.now(tz=timezone.utc)
        raise

    with get_session() as session:
        job = session.get(Job, job_id)
        job.status = "failed" if result.status in ("failed", "stopped") else "succeeded"
        job.updated_at = datetime.now(tz=timezone.utc)
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="video_agent_run",
                entity_type="videos",
                entity_id=industry,
                details={
                    "status": result.status,
                    "requested": result.requested,
                    "saved": [v["video_id"] for v in result.videos],
                    "left_out": len(result.left_out),
                    "new_count": result.new_count,
                    "checked_count": result.checked_count,
                    "skipped_sources": len(result.skipped_sources),
                    "log_file": result.log_file,
                    "youtube_api_calls": result.youtube_api_calls,
                },
            )
        )

    return dataclasses.asdict(result)


@router.post("/{video_row_id}/save")
def save_video(video_row_id: int, current_user: CurrentUser = Depends(get_current_user)) -> dict:
    """Starts downloading the kept video from YouTube, in its highest resolution, in the background, and answers at
    once with the video marked saving. A video that is saving or saved stays as it is; one that failed is tried again.
    Whoever saved it gets an in-app notification when it's done."""
    stem = uuid.uuid4().hex
    try:
        with get_session() as session:
            row = session.get(VideoRow, video_row_id)
            if row is None:
                raise HTTPException(status_code=404, detail=NOT_KEPT)
            saved = session.query(SavedVideo).filter_by(video_id=video_row_id).one_or_none()
            if saved is None:
                saved = SavedVideo(video_id=video_row_id, status=SAVING, file_link=stem, saved_by_id=current_user.id)
                session.add(saved)
                session.flush()
            elif not video_saves.claim_retry(session, saved.id, stem, current_user.id):
                return _items(session, [row])[0]  # already saving or saved
            else:
                session.refresh(saved)
            saved_id, url, title, duration = saved.id, row.url, row.title, row.duration_seconds
            item = _items(session, [row])[0]
    except IntegrityError:  # someone else clicked Save on it at the same moment
        with get_session() as session:
            return _items(session, [session.get(VideoRow, video_row_id)])[0]

    # After the commit, so the download sees the row.
    video_saves.start(saved_id, url, title, current_user.id, duration)
    # Starting, or waiting for a free download slot.
    item["saved"]["progress"] = video_saves.progress(saved_id) or item["saved"]["progress"]
    return item


@router.get("/saved")
def list_saved_videos(
    state: str | None = Query(
        None,
        pattern="^(draft|in_review|ready_to_post|scheduled|posted|saving|failed)$",
        description="draft: saved, not sent for approval (or sent back); in_review: with Marketing or the Director; "
                    "ready_to_post: the Director approved; scheduled: approved, with a time to post; posted; saving; "
                    "failed",
    ),
    search: str | None = None,
    limit: int = Query(24, ge=1, le=100),
    offset: int = Query(0, ge=0),
    _user: CurrentUser = Depends(get_current_user),
) -> dict:
    """The Saved videos page: saved videos (as the Video Agent lists them, each with its saved copy), newest save first;
    with how many there are in each state and the space the saved files take (summary)."""
    with get_session() as session:
        summary = {"count": 0, "total_bytes": 0, **dict.fromkeys(SAVED_STATES, 0)}
        counted, latest = _with_latest_review(
            session.query(SavedVideo.status, SavedVideo.posted_at, SavedVideo.scheduled_for, SavedVideo.file_size)
        )
        for status, posted_at, scheduled_for, size, review_status, review_stage in counted.add_columns(
            latest.status, latest.stage
        ):
            summary["count"] += 1
            last = VideoReview(status=review_status, stage=review_stage) if review_status else None
            stage = reviews.review_stage(posted_at is not None, last, scheduled=scheduled_for is not None)
            state_of = reviews.saved_state(status, stage)
            summary[state_of] = summary.get(state_of, 0) + 1
            if status == READY:
                summary["total_bytes"] += size or 0

        query = session.query(VideoRow).join(SavedVideo, SavedVideo.video_id == VideoRow.id)
        if state:
            query, latest = _with_latest_review(query)
            query = query.filter(_state_filter(state, latest))
        if search:
            like = f"%{search}%"
            query = query.filter(or_(VideoRow.title.ilike(like), VideoRow.channel.ilike(like)))
        total = query.count()
        rows = query.order_by(SavedVideo.saved_at.desc(), SavedVideo.id.desc()).offset(offset).limit(limit).all()
        return {"total": total, "items": _items(session, rows), "summary": summary}


ON_LINKEDIN_ROLES = "Only a Marketing Head, Director or Admin can delete a video that is on LinkedIn."
BEING_POSTED = "It's being posted on LinkedIn right now. Try again once that's done."


def _delete_saved(ids: list[int], user: CurrentUser) -> dict:
    """Deletes saved videos: their records and files. One still saving stops its download (which then removes its own
    files). The videos stay in the Video Agent's kept videos, where Save can download them again.

    A video that is on LinkedIn can only be deleted by a Marketing Head, Director or Admin, and the app deletes it on
    LinkedIn first when it knows its ID (it posted it, or the pasted link has one); when LinkedIn refuses, the video
    stays. A video being posted right now stays too. Those are `skipped`, each with the reason and the HTTP status the
    single delete answers."""
    skipped: list[dict] = []
    on_linkedin: dict[int, tuple[str | None, str | None]] = {}
    with get_session() as session:
        rows = session.query(SavedVideo).filter(SavedVideo.id.in_(ids)).all()
        attempts = video_posting.latest_attempts(session, [r.id for r in rows])
        for r in rows:
            view = video_posting.attempt_view(attempts.get(r.id))
            if view and view["state"] == ATTEMPT_SENDING:
                skipped.append({"id": r.id, "reason": BEING_POSTED, "status": 409})
            elif r.posted_at is not None and user.role not in LINKEDIN_REMOVE_ROLES:
                skipped.append({"id": r.id, "reason": ON_LINKEDIN_ROLES, "status": 403})
            elif r.posted_at is not None:
                on_linkedin[r.id] = (r.platform_post_id, r.post_url)

    # On LinkedIn first, outside any transaction: no row stays locked while LinkedIn answers.
    deleted_urns: dict[int, str | None] = {}
    for saved_id, (known_id, link) in on_linkedin.items():
        try:
            removed = linkedin.delete_published(known_id, link)
        except linkedin.LinkedInError as exc:
            skipped.append({"id": saved_id, "reason": f"It wasn't deleted, because LinkedIn didn't delete it there. "
                                                      f"{exc.message}", "status": 502})
            continue
        deleted_urns[saved_id] = linkedin.deletable_urn(known_id, link) if removed else None

    keep = {item["id"] for item in skipped}
    with get_session() as session:
        rows = session.query(SavedVideo).filter(SavedVideo.id.in_([i for i in ids if i not in keep])).all()
        gone = [(r.id, r.status, r.file_link, r.file_size or 0) for r in rows]
        gone_ids = [g[0] for g in gone]
        # Its review history and posting tries go with it (the tables' foreign keys cascade too; this also covers
        # SQLite).
        session.query(VideoReview).filter(VideoReview.saved_video_id.in_(gone_ids)).delete(synchronize_session=False)
        session.query(VideoPostAttempt).filter(VideoPostAttempt.saved_video_id.in_(gone_ids)).delete(
            synchronize_session=False
        )
        titles = dict(session.query(VideoRow.id, VideoRow.title).filter(VideoRow.id.in_([r.video_id for r in rows])))
        for r in rows:
            session.add(
                AuditLog(
                    user_id=user.id,
                    action="delete_saved_video",
                    entity_type="video",
                    entity_id=str(r.video_id),
                    details={"title": titles.get(r.video_id), "saved_video_id": r.id, "status": r.status,
                             "file_size": r.file_size, "resolution": r.resolution,
                             "was_posted": r.posted_at is not None, "post_url": r.post_url,
                             "deleted_on_linkedin": deleted_urns.get(r.id)},
                )
            )
            session.delete(r)
    for saved_id, status, file_link, _size in gone:
        if status == SAVING and video_saves.is_running(saved_id):
            video_saves.stop(saved_id)
        else:
            video_saves.remove_files(file_link)
    return {
        "deleted": [g[0] for g in gone],
        "freed_bytes": sum(g[3] for g in gone if g[1] == READY),
        "skipped": [{"id": item["id"], "reason": item["reason"]} for item in skipped],
        "_statuses": {item["id"]: item["status"] for item in skipped},
    }


@router.delete("/saved/{saved_id}", status_code=204)
def delete_saved_video(saved_id: int, current_user: CurrentUser = Depends(get_current_user)) -> None:
    """Deletes a saved video (see _delete_saved): 403 when it is on LinkedIn and the person isn't a Marketing Head,
    Director or Admin; 502 when LinkedIn didn't delete it there; 409 while it is being posted."""
    result = _delete_saved([saved_id], current_user)
    if result["skipped"]:
        raise HTTPException(status_code=result["_statuses"][saved_id], detail=result["skipped"][0]["reason"])
    if not result["deleted"]:
        raise HTTPException(status_code=404, detail=NO_SAVED_VIDEO)


@router.post("/saved/delete")
def delete_saved_videos(payload: DeleteSavedVideosRequest, current_user: CurrentUser = Depends(get_current_user)) -> dict:
    """Deletes several saved videos at once (see _delete_saved); ids that don't exist (any more) are left out. Answers
    with the ids deleted, the bytes freed and the ones skipped, each with the reason."""
    if not payload.ids:
        return {"deleted": [], "freed_bytes": 0, "skipped": []}
    result = _delete_saved(payload.ids[:200], current_user)
    result.pop("_statuses")
    return result


@router.post("/saved/{saved_id}/save-again")
def save_video_again(saved_id: int, current_user: CurrentUser = Depends(get_current_user)) -> dict:
    """Downloads the saved video again, in the highest resolution YouTube has, in the background, and answers at once:
    the saved copy (such as one saved in 360p) is replaced. It stays marked as posted. A failed save is tried again; one
    that is saving stays as it is."""
    stem = uuid.uuid4().hex
    with get_session() as session:
        saved = session.get(SavedVideo, saved_id)
        if saved is None:
            raise HTTPException(status_code=404, detail=NO_SAVED_VIDEO)
        row = session.get(VideoRow, saved.video_id)
        old_link, was, old_resolution = saved.file_link, saved.status, saved.resolution
        if was == SAVING or not video_saves.claim_retry(session, saved_id, stem, current_user.id, from_status=was):
            return _items(session, [row])[0]
        session.refresh(saved)
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="save_video_again",
                entity_type="video",
                entity_id=str(row.id),
                details={"was": was, "resolution": old_resolution},
            )
        )
        url, title, duration = row.url, row.title, row.duration_seconds
        item = _items(session, [row])[0]
    if was == READY:
        video_saves.remove_files(old_link)
    video_saves.start(saved_id, url, title, current_user.id, duration)
    item["saved"]["progress"] = video_saves.progress(saved_id) or item["saved"]["progress"]
    return item


@router.get("/saved/{saved_id}/poster")
def get_saved_video_poster(saved_id: int, key: str) -> FileResponse:
    """A still from the saved video (JPEG, 360 px high) for its card. Needs the key in the video's poster_url instead of
    the sign-in header, so an <img> can show it. Doesn't touch the database."""
    poster = video_saves.poster_for(saved_id, key)
    if poster is None:
        raise HTTPException(status_code=404, detail="This video has no poster.")
    return FileResponse(poster, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})


@router.get("/saved/{saved_id}/links")
def saved_video_links(saved_id: int, _user: CurrentUser = Depends(get_current_user)) -> dict:
    """Links that play (preview_url) and download (download_url) the saved MP4 for the next hour. Relative to this
    API."""
    with get_session() as session:
        saved = session.get(SavedVideo, saved_id)
        if saved is None:
            raise HTTPException(status_code=404, detail=NO_SAVED_VIDEO)
        if saved.status != READY:
            raise HTTPException(status_code=409, detail="This video isn't saved yet.")
        path = resolve_saved_video_path(saved.file_link)
    if not path.is_file():
        video_saves.mark_missing(saved_id)
        raise HTTPException(
            status_code=404, detail="The saved video file is missing from the app's file storage. Save it again."
        )
    return video_saves.file_links(saved_id)


@router.get("/saved/{saved_id}/file")
def get_saved_video_file(saved_id: int, key: str, download: bool = False) -> FileResponse:
    """The saved MP4: plays in the browser (seeking works), or with download=1 downloads, named after the video.
    Needs the key from /links instead of the sign-in header, so a <video> element and a plain link can open it."""
    if not video_saves.link_is_valid(saved_id, key):
        raise HTTPException(status_code=403, detail="This link has expired. Open the video again in the app.")
    with get_session() as session:
        saved = session.get(SavedVideo, saved_id)
        if saved is None or saved.status != READY:
            raise HTTPException(status_code=404, detail=NO_SAVED_VIDEO)
        title = session.get(VideoRow, saved.video_id).title
        path = resolve_saved_video_path(saved.file_link)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="The saved video file is missing from the app's file storage.")
    name = _UNSAFE_IN_FILENAME.sub(" ", title).strip()[:100] or "video"
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=f"{name}.mp4",
        content_disposition_type="attachment" if download else "inline",
    )


def _draft_caption(saved_id: int) -> tuple[int, int | None, str | None]:
    """The kept video's id, the newest review's id and the caption now, of a saved video whose caption can change.
    404 when it doesn't exist, 409 (with why) while its caption is in review, approved or posted."""
    with get_session() as session:
        saved = session.get(SavedVideo, saved_id)
        if saved is None:
            raise HTTPException(status_code=404, detail=NO_SAVED_VIDEO)
        latest = reviews.latest_review(session, saved_id)
        lock = reviews.caption_lock(reviews.stage_of(saved, latest))
        if lock:
            raise HTTPException(status_code=409, detail=lock)
        now = reviews.current_caption(session, saved, latest, {})
        return saved.video_id, (latest.id if latest else None), (now["text"] if now else None)


@router.put("/saved/{saved_id}/caption")
def save_video_caption(
    saved_id: int, payload: SaveCaptionRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """Keeps the caption as the person edited it, so it is there next time, for everyone and in the Assistant's chat.
    It isn't sent for approval. Refused (409) while the caption is in review, approved or posted."""
    video_row_id, after_review_id, now = _draft_caption(saved_id)
    if not payload.text.strip():
        raise HTTPException(status_code=400, detail="The caption is empty.")
    return video_captions.save_text(video_row_id, saved_id, current_user.id, payload.text, before=now,
                                    after_review_id=after_review_id)


@router.post("/saved/{saved_id}/caption")
def saved_video_caption(
    saved_id: int, rewrite: bool = False, payload: WriteCaptionRequest | None = None,
    current_user: CurrentUser = Depends(get_current_user),
) -> dict:
    """The caption for posting the saved video on LinkedIn (Generate caption / Write again in its Preview): the one
    written before or, when there is none yet (or rewrite), a new one written by AI from the video's stored transcript.
    With a request ("focus on cost", "make the first line shorter") AI changes the caption they have to fit it, or
    writes a new one that does (none yet, or rewrite), from what the video says. What the person adds themselves goes
    in and is listed in not_in_video ([{text, why}]); could_not says what it left out and why. A new one takes as long as the model does (seconds). Refused (409) while the caption is in review, approved or
    posted. Answers caption, hashtags, text (the caption and hashtags as one post text), from, note (where it came
    from, in a sentence), written_at and written_by."""
    video_row_id, after_review_id, now = _draft_caption(saved_id)
    asked = payload or WriteCaptionRequest()
    try:
        return video_captions.caption_for(
            video_row_id, saved_id, current_user.id, rewrite=rewrite, after_review_id=after_review_id,
            request=asked.request, current=(asked.current or "").strip() or now,
        )
    except video_captions.CaptionError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None


def _postable_saved_video(session, saved_id: int, doing: str, done: str) -> tuple[SavedVideo, VideoReview]:
    """The saved video (locked until the transaction ends, so two clicks can't both change it) and its approving
    review, once the Director approved its caption and it isn't posted yet. `doing` ("scheduling it") and `done`
    ("scheduled") name the action in the refusals."""
    saved = session.query(SavedVideo).filter(SavedVideo.id == saved_id).with_for_update().one_or_none()
    if saved is None:
        raise HTTPException(status_code=404, detail=NO_SAVED_VIDEO)
    if saved.status != READY:
        raise HTTPException(status_code=409, detail=f"Save the video before {doing}.")
    if saved.posted_at is not None:
        raise HTTPException(status_code=409, detail="This video is already marked as posted.")
    latest = reviews.latest_review(session, saved_id)
    if reviews.stage_of(saved, latest) not in reviews.POSTABLE:
        raise HTTPException(
            status_code=409,
            detail=f"This video can be {done} once the Director approves its caption. Send it for approval from its "
                   "Preview.",
        )
    return saved, latest


@router.post("/saved/{saved_id}/schedule")
def schedule_video(
    saved_id: int, payload: ScheduleVideoRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """Sets (or changes) the time to post the saved video, in IST, as for an approved post. Anyone signed in, once the
    Director approved its caption. When the time arrives the app posts it on LinkedIn by itself (app/scheduler.py);
    when it can't, whoever scheduled and saved it get a reminder to post it by hand. Answers the video as the lists
    show it."""
    try:
        when = parse_ist_schedule(payload.scheduled_at_ist)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with get_session() as session:
        saved, _latest = _postable_saved_video(session, saved_id, "scheduling it", "scheduled")
        saved.scheduled_for = when
        saved.scheduled_by_id = current_user.id
        saved.due_notified_at = None
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="schedule_video",
                entity_type="video",
                entity_id=str(saved.video_id),
                details={"saved_video_id": saved_id, "scheduled_for_utc": when.isoformat()},
            )
        )
        session.flush()
        return _items(session, [session.get(VideoRow, saved.video_id)])[0]


@router.post("/saved/{saved_id}/unschedule")
def unschedule_video(saved_id: int, current_user: CurrentUser = Depends(get_current_user)) -> dict:
    """Removes the saved video's time to post: it stays approved and is ready to post again."""
    with get_session() as session:
        saved = session.query(SavedVideo).filter(SavedVideo.id == saved_id).with_for_update().one_or_none()
        if saved is None:
            raise HTTPException(status_code=404, detail=NO_SAVED_VIDEO)
        if saved.scheduled_for is None or saved.posted_at is not None:
            raise HTTPException(status_code=409, detail="This video isn't scheduled.")
        saved.scheduled_for = None
        saved.scheduled_by_id = None
        saved.due_notified_at = None
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="unschedule_video",
                entity_type="video",
                entity_id=str(saved.video_id),
                details={"saved_video_id": saved_id},
            )
        )
        session.flush()
        return _items(session, [session.get(VideoRow, saved.video_id)])[0]


@router.post("/saved/{saved_id}/mark-posted")
def mark_video_posted(
    saved_id: int, payload: MarkVideoPostedRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """Someone posted the saved video on LinkedIn by hand, with its approved caption, and confirms it here, optionally
    with the link to the post. Only once the Director approved it (scheduled or not). Whoever saved it or sent it for
    approval hears of it, as for a post."""
    url = (payload.post_url or "").strip() or None
    if url is not None and not url.lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="The link to the post should start with https://")
    if url is not None and len(url) > 1000:
        raise HTTPException(status_code=400, detail="The link to the post is too long.")
    with get_session() as session:
        saved, latest = _postable_saved_video(session, saved_id, "marking it as posted", "posted")
        attempt = video_posting.attempt_view(video_posting.latest_attempt(session, saved_id))
        if attempt and attempt["state"] == ATTEMPT_SENDING:
            raise HTTPException(status_code=409, detail="The app is posting this video on LinkedIn right now. Wait "
                                                        "until that's done.")
        saved.posted_at = datetime.now(timezone.utc)
        saved.posted_by_id = current_user.id
        saved.post_url = url
        video = session.get(VideoRow, saved.video_id)
        reviews.notify(
            session,
            [u for u in reviews.creators(saved, latest) if u != current_user.id],
            "post_posted",
            f"{current_user.name} posted the video \"{video.title}\" on LinkedIn.",
            reviews.creator_link(saved.id),
        )
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="mark_video_posted",
                entity_type="video",
                entity_id=str(saved.video_id),
                details={"title": video.title, "saved_video_id": saved_id, "post_url": url,
                         "caption": latest.caption, "review_id": latest.id,
                         "scheduled_for_utc": _iso(saved.scheduled_for)},
            )
        )
        session.flush()
        return _items(session, [video])[0]


def _publish_state(saved_id: int) -> dict:
    """The video's latest try at posting it on LinkedIn (attempt) and the video as the lists show it (video)."""
    with get_session() as session:
        saved = session.get(SavedVideo, saved_id)
        if saved is None:
            raise HTTPException(status_code=404, detail=NO_SAVED_VIDEO)
        attempt = video_posting.attempt_view(video_posting.latest_attempt(session, saved_id))
        return {"attempt": attempt, "video": _items(session, [session.get(VideoRow, saved.video_id)])[0]}


@router.post("/saved/{saved_id}/publish")
def publish_video(saved_id: int, payload: PublishVideoRequest | None = None,
                  current_user: CurrentUser = Depends(get_current_user)) -> dict:
    """Starts posting the saved video on LinkedIn now, with the caption the Director approved, as the profile or page in
    backend/.env (anyone signed in). Answers at once with the try in state Sending: the upload and LinkedIn's processing
    run in the background (minutes); GET this path to check back. 409 (or 404) when it can't start; nothing is sent
    then."""
    confirm = payload.confirm_not_posted if payload else False
    try:
        video_posting.start(saved_id, current_user.id, confirm_not_posted=confirm)
    except PublishRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from None
    return _publish_state(saved_id)


@router.get("/saved/{saved_id}/publish")
def video_publish_state(saved_id: int, _user: CurrentUser = Depends(get_current_user)) -> dict:
    """How the latest try at posting the saved video on LinkedIn is going (null when the app never tried), and the
    video as the lists show it. The dialog asks every few seconds while the try is Sending."""
    return _publish_state(saved_id)


@router.post("/saved/{saved_id}/remove-from-linkedin")
def remove_video_from_linkedin(
    saved_id: int,
    payload: RemoveVideoRequest | None = None,
    current_user: CurrentUser = Depends(require_roles(*LINKEDIN_REMOVE_ROLES)),
) -> dict:
    """Takes a posted video off LinkedIn (deleted there when the app knows its ID) and back to Ready to post, its
    schedule cleared (Marketing Head, Director, Admin). Answers state removed | moved_back, a message, and the video
    as the lists show it. Nothing changes when LinkedIn refuses (502) or it can't be done (409)."""
    try:
        done = video_posting.remove(saved_id, current_user.id, app_only=payload.app_only if payload else False)
    except PublishRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from None
    state = _publish_state(saved_id)
    return {"state": done.state, "message": done.message, "video": state["video"]}


@router.get("/approved")
def list_approved_videos(industry: str | None = None, _user: CurrentUser = Depends(get_current_user)) -> list[dict]:
    """The Approved page's videos: saved videos whose caption the Director approved (ready to post, scheduled or
    posted), newest approval first. Each is the video as the lists show it (with `saved`), plus the approved caption,
    who sent it for approval and when the Director approved it, and by whom."""
    with get_session() as session:
        query, latest = _with_latest_review(session.query(VideoRow).join(SavedVideo, SavedVideo.video_id == VideoRow.id))
        query = query.add_entity(latest).filter(
            SavedVideo.status == READY, latest.status == reviews.APPROVED, latest.stage == STAGE_DIRECTOR
        )
        if industry:
            query = query.join(Industry, VideoRow.industry_id == Industry.id).filter(Industry.name == industry)
        rows = query.order_by(latest.reviewed_at.desc(), latest.id.desc()).all()
        listed = {item["id"]: item for item in _items(session, [video for video, _review in rows])}
        user_ids = {u for _video, r in rows for u in (r.requested_by_id, r.reviewed_by_id) if u}
        names = dict(session.query(User.id, User.name).filter(User.id.in_(user_ids)).all()) if user_ids else {}
        return [
            {
                **listed[video.id],
                "approval": {
                    "review_id": review.id,
                    "caption": review.caption,  # exactly as approved, hashtags included
                    "sent_by": names.get(review.requested_by_id),
                    "approved_by": names.get(review.reviewed_by_id),
                    "approved_at": _iso(review.reviewed_at),
                },
            }
            for video, review in rows
        ]
