"""Video Agent: the regular YouTube videos (never Shorts) it kept (3 minutes or shorter, inside Dynatech's scope)
and the button that runs it. Topics never come from videos; see video_agent/agent.py.

Like a research run, a Video Agent run is tracked as a `jobs` row and an `audit_log` entry and runs inside the request.

Save downloads a kept video from YouTube in its highest resolution, in the background (app/video_saves.py), into the
app's file storage, recorded in `saved_videos`. A saved video plays in the app (Preview) through a short-lived link.
The app doesn't post to LinkedIn itself: the person downloads the MP4, posts it there and confirms it here
(mark-posted), as for approved posts. The Post on LinkedIn dialog offers a caption, written by AI from the video's
transcript, which is stored when the video is saved (app/video_captions.py).
"""
from __future__ import annotations

import dataclasses
import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from app import video_captions, video_saves
from app.auth import CurrentUser, get_current_user, get_signed_in_user_id
from app.db.models import AuditLog, Industry, Job, SavedVideo, User
from app.db.models import Video as VideoRow
from app.db.session import get_session
from app.storage import resolve_saved_video_path
from app.video_saves import FAILED, READY, SAVING
from research_agent.config import load_config
from video_agent.agent import DEFAULT_VIDEOS_PER_RUN, MAX_VIDEOS_PER_RUN, run_video_agent, video_item

router = APIRouter(prefix="/videos", tags=["videos"])

_UNSAFE_IN_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
NOT_KEPT = "This video isn't in the kept videos any more."
NO_SAVED_VIDEO = "This saved video doesn't exist any more."


class MarkVideoPostedRequest(BaseModel):
    post_url: str | None = None
    caption: str | None = None  # the caption it was posted with, as the dialog showed it (kept in audit_log)


CAPTION_MAX_CHARS = 3000  # LinkedIn's limit for a post's text


class DeleteSavedVideosRequest(BaseModel):
    ids: list[int]


SAVED_STATES = ("ready", "posted", "saving", "failed")  # ready: saved, not posted on LinkedIn yet


def _saved_state(status: str, posted_at: datetime | None) -> str:
    if status == READY:
        return "posted" if posted_at else "ready"
    return status


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _items(session, rows: list[VideoRow]) -> list[dict]:
    """Videos as the Video Agent page lists them, each with its saved copy (None until someone saves it)."""
    ids = [r.id for r in rows]
    saved = {s.video_id: s for s in session.query(SavedVideo).filter(SavedVideo.video_id.in_(ids))} if ids else {}
    user_ids = {uid for s in saved.values() for uid in (s.saved_by_id, s.posted_by_id) if uid}
    names = dict(session.query(User.id, User.name).filter(User.id.in_(user_ids)).all()) if user_ids else {}

    def saved_item(s: SavedVideo | None, duration: int | None) -> dict | None:
        if s is None:
            return None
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
def lookup_videos(ids: list[int] = Query(...), _user: CurrentUser = Depends(get_current_user)) -> dict:
    """These kept videos as the page lists them: the page asks once a save stops running, to show how it ended."""
    with get_session() as session:
        rows = session.query(VideoRow).filter(VideoRow.id.in_(ids[:100])).all()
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

    result = run_video_agent(load_config(), industry, count=count, user_id=current_user.id)

    with get_session() as session:
        job = session.get(Job, job_id)
        job.status = "failed" if result.status == "failed" else "succeeded"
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
        None, pattern="^(ready|posted|saving|failed)$", description="ready: saved, not posted on LinkedIn yet"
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
        for status, posted_at, size in session.query(SavedVideo.status, SavedVideo.posted_at, SavedVideo.file_size):
            summary["count"] += 1
            state_of = _saved_state(status, posted_at)
            summary[state_of] = summary.get(state_of, 0) + 1
            if status == READY:
                summary["total_bytes"] += size or 0

        query = session.query(VideoRow).join(SavedVideo, SavedVideo.video_id == VideoRow.id)
        if state in ("ready", "posted"):
            posted = SavedVideo.posted_at.is_not(None) if state == "posted" else SavedVideo.posted_at.is_(None)
            query = query.filter(SavedVideo.status == READY, posted)
        elif state:
            query = query.filter(SavedVideo.status == state)
        if search:
            like = f"%{search}%"
            query = query.filter(or_(VideoRow.title.ilike(like), VideoRow.channel.ilike(like)))
        total = query.count()
        rows = query.order_by(SavedVideo.saved_at.desc(), SavedVideo.id.desc()).offset(offset).limit(limit).all()
        return {"total": total, "items": _items(session, rows), "summary": summary}


def _delete_saved(ids: list[int], user_id: int) -> dict:
    """Deletes saved videos: their records and files. One still saving stops its download (which then removes its own
    files). The videos stay in the Video Agent's kept videos, where Save can download them again."""
    with get_session() as session:
        rows = session.query(SavedVideo).filter(SavedVideo.id.in_(ids)).all()
        gone = [(r.id, r.status, r.file_link, r.file_size or 0) for r in rows]
        for r in rows:
            session.add(
                AuditLog(
                    user_id=user_id,
                    action="delete_saved_video",
                    entity_type="video",
                    entity_id=str(r.video_id),
                    details={"status": r.status, "file_size": r.file_size, "resolution": r.resolution,
                             "was_posted": r.posted_at is not None},
                )
            )
            session.delete(r)
    for saved_id, status, file_link, _size in gone:
        if status == SAVING and video_saves.is_running(saved_id):
            video_saves.stop(saved_id)
        else:
            video_saves.remove_files(file_link)
    return {"deleted": [g[0] for g in gone], "freed_bytes": sum(g[3] for g in gone if g[1] == READY)}


@router.delete("/saved/{saved_id}", status_code=204)
def delete_saved_video(saved_id: int, current_user: CurrentUser = Depends(get_current_user)) -> None:
    """Deletes a saved video (see _delete_saved)."""
    if not _delete_saved([saved_id], current_user.id)["deleted"]:
        raise HTTPException(status_code=404, detail=NO_SAVED_VIDEO)


@router.post("/saved/delete")
def delete_saved_videos(payload: DeleteSavedVideosRequest, current_user: CurrentUser = Depends(get_current_user)) -> dict:
    """Deletes several saved videos at once (see _delete_saved); ids that don't exist (any more) are skipped. Answers
    with the ids deleted and the bytes freed."""
    if not payload.ids:
        return {"deleted": [], "freed_bytes": 0}
    return _delete_saved(payload.ids[:200], current_user.id)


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


@router.post("/saved/{saved_id}/caption")
def saved_video_caption(
    saved_id: int, rewrite: bool = False, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """The caption for posting the saved video on LinkedIn: the one written before or, when there is none yet (or
    rewrite), a new one written by AI from the video's stored transcript. A new one takes as long as the model does
    (seconds). Answers caption, hashtags, text (the caption and hashtags as one post text), from, note (where it came
    from, in a sentence), written_at and written_by."""
    with get_session() as session:
        saved = session.get(SavedVideo, saved_id)
        if saved is None:
            raise HTTPException(status_code=404, detail=NO_SAVED_VIDEO)
        video_row_id = saved.video_id
    try:
        return video_captions.caption_for(video_row_id, saved_id, current_user.id, rewrite=rewrite)
    except video_captions.CaptionError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None


@router.post("/saved/{saved_id}/mark-posted")
def mark_video_posted(
    saved_id: int, payload: MarkVideoPostedRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """Someone posted the saved video on LinkedIn and confirms it here, optionally with the link to the post. The
    app never marks a video as posted by itself."""
    url = (payload.post_url or "").strip() or None
    if url is not None and not url.lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="The link to the post should start with https://")
    if url is not None and len(url) > 1000:
        raise HTTPException(status_code=400, detail="The link to the post is too long.")
    caption = (payload.caption or "").strip() or None
    if caption is not None and len(caption) > CAPTION_MAX_CHARS:
        raise HTTPException(
            status_code=400, detail=f"The caption is longer than LinkedIn's {CAPTION_MAX_CHARS:,} characters."
        )
    with get_session() as session:
        saved = session.get(SavedVideo, saved_id)
        if saved is None:
            raise HTTPException(status_code=404, detail=NO_SAVED_VIDEO)
        if saved.status != READY:
            raise HTTPException(status_code=409, detail="Save the video before marking it as posted.")
        if saved.posted_at is not None:
            raise HTTPException(status_code=409, detail="This video is already marked as posted.")
        saved.posted_at = datetime.now(timezone.utc)
        saved.posted_by_id = current_user.id
        saved.post_url = url
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="mark_video_posted",
                entity_type="video",
                entity_id=str(saved.video_id),
                details={"post_url": url, "caption": caption},
            )
        )
        session.flush()
        return _items(session, [session.get(VideoRow, saved.video_id)])[0]
