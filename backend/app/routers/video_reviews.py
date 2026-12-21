"""Saved videos' review before posting on LinkedIn: sending a video's caption for approval, the Video approvals page
(Marketing, then the Director) and the review state the Preview shows. The rules are in app/video_reviews.py.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app import video_reviews as rules
from app import video_saves
from app.auth import CurrentUser, get_current_user, require_roles
from app.db.models import AuditLog, SavedVideo, User, VideoReview
from app.db.models import Video as VideoRow
from app.db.session import get_session
from app.video_saves import READY, SAVING
from app.workflow import STAGE_DIRECTOR, STAGE_MARKETING, STAGE_ROLES, review_refusal, stages_for_role

router = APIRouter(prefix="/videos", tags=["video reviews"])

REVIEWERS = ("marketing_head", "director", "admin")
NO_SAVED_VIDEO = "This saved video doesn't exist any more."
NO_REVIEW = "This review doesn't exist any more. The saved video may have been deleted."


class SubmitVideoRequest(BaseModel):
    caption: str


class RejectVideoRequest(BaseModel):
    note: str = ""


def _locked_saved_video(session, saved_id: int) -> SavedVideo:
    """The saved video, locked until the transaction ends, so two clicks can't both change its review."""
    saved = session.query(SavedVideo).filter(SavedVideo.id == saved_id).with_for_update().one_or_none()
    if saved is None:
        raise HTTPException(status_code=404, detail=NO_SAVED_VIDEO)
    return saved


@router.get("/saved/{saved_id}/review")
def get_video_review(saved_id: int, _user: CurrentUser = Depends(get_current_user)) -> dict:
    """The saved video's review: stage, the caption to show, the reviewer's comment when sent back, why the caption is
    locked (if it is) and the history (see app/video_reviews.py review_summary)."""
    with get_session() as session:
        saved = session.get(SavedVideo, saved_id)
        if saved is None:
            raise HTTPException(status_code=404, detail=NO_SAVED_VIDEO)
        return rules.review_summary(session, saved)


@router.post("/saved/{saved_id}/submit-for-review")
def submit_video_for_review(
    saved_id: int, payload: SubmitVideoRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """Sends the saved video's caption, exactly as given (hashtags included), to Marketing for approval. Anyone signed
    in can send a saved video that is a draft (never sent, or sent back with changes requested)."""
    caption = (payload.caption or "").strip()
    if not caption:
        raise HTTPException(status_code=400, detail="Write a caption before you send the video for approval.")
    if len(caption) > rules.CAPTION_MAX_CHARS:
        raise HTTPException(
            status_code=400, detail=f"The caption is longer than LinkedIn's {rules.CAPTION_MAX_CHARS:,} characters."
        )
    with get_session() as session:
        saved = _locked_saved_video(session, saved_id)
        if saved.status != READY:
            raise HTTPException(
                status_code=409,
                detail="The video is still saving. Send it for approval once it's saved." if saved.status == SAVING
                else "The video isn't saved. Save it again, then send it for approval.",
            )
        latest = rules.latest_review(session, saved_id)
        stage = rules.stage_of(saved, latest)
        if stage != rules.DRAFT:
            raise HTTPException(status_code=409, detail=f"This video is {rules.stage_words(stage)}.")
        video = session.get(VideoRow, saved.video_id)

        session.add(VideoReview(saved_video_id=saved_id, stage=STAGE_MARKETING, status=rules.PENDING, caption=caption,
                                requested_by_id=current_user.id))
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="submit_video_for_review",
                entity_type="video",
                entity_id=str(saved.video_id),
                details={"saved_video_id": saved_id, "caption": caption, "again": latest is not None},
            )
        )
        # Not whoever saved or sent it: they can't review it.
        reviewers = rules.users_with_roles(session, STAGE_ROLES[STAGE_MARKETING], {current_user.id, saved.saved_by_id})
        rules.notify(
            session, reviewers, "review_requested",
            f"{current_user.name} sent the video \"{video.title}\" for Marketing review.", rules.REVIEWER_LINK,
        )
        session.flush()
        return rules.review_summary(session, saved)


@router.get("/reviews")
def list_video_reviews(
    status: str = Query("pending", pattern="^(pending|approved|rejected)$"),
    stage: str | None = Query(None, pattern="^(marketing|director)$"),
    current_user: CurrentUser = Depends(require_roles(*REVIEWERS)),
) -> list[dict]:
    """The Video approvals page: review steps (pending ones by default), newest first. A Marketing Head sees the
    Marketing stage, a Director the Director stage, an Admin both; `stage` narrows it. A pending row says why the
    current user can't act on it (review_blocked: their own video), or null."""
    allowed = stages_for_role(current_user.role)
    if stage is not None and stage not in allowed:
        raise HTTPException(status_code=403, detail="You can't see reviews for that stage.")
    with get_session() as session:
        rows = (
            session.query(VideoReview, SavedVideo, VideoRow)
            .join(SavedVideo, SavedVideo.id == VideoReview.saved_video_id)
            .join(VideoRow, VideoRow.id == SavedVideo.video_id)
            .filter(VideoReview.status == status, VideoReview.stage.in_([stage] if stage else allowed))
            .order_by(VideoReview.requested_at.desc(), VideoReview.id.desc())
            .all()
        )
        user_ids = {u for review, saved, _v in rows for u in (review.requested_by_id, review.reviewed_by_id,
                                                                saved.saved_by_id) if u}
        names = dict(session.query(User.id, User.name).filter(User.id.in_(user_ids)).all()) if user_ids else {}
        return [
            {
                "id": review.id,
                "saved_video_id": saved.id,
                "video_id": video.id,
                "stage": review.stage,
                "status": review.status,
                "title": video.title,
                "channel": video.channel,
                "url": video.url,
                "duration_seconds": video.duration_seconds,
                "poster_url": (video_saves.poster_link(saved.id, saved.file_link, video.duration_seconds)
                               if saved.status == READY else None),
                "file_ready": saved.status == READY,
                "caption": review.caption,
                "saved_by": names.get(saved.saved_by_id),
                "requested_by": names.get(review.requested_by_id),
                "requested_at": review.requested_at.isoformat() if review.requested_at else None,
                "reviewed_by": names.get(review.reviewed_by_id) if review.reviewed_by_id else None,
                "reviewed_at": review.reviewed_at.isoformat() if review.reviewed_at else None,
                "review_note": review.review_note,
                "review_blocked": (
                    review_refusal(current_user.role, review.stage, current_user.id, saved.saved_by_id,
                                   review.requested_by_id, own=rules.OWN)
                    if review.status == rules.PENDING else None
                ),
            }
            for review, saved, video in rows
        ]


def _review_context(session, review_id: int, current_user: CurrentUser) -> tuple[VideoReview, SavedVideo, VideoRow]:
    """The pending review step (locked until the transaction ends) with its saved and kept video, after the role and
    own-video checks."""
    review = session.query(VideoReview).filter(VideoReview.id == review_id).with_for_update().one_or_none()
    if review is None:
        raise HTTPException(status_code=404, detail=NO_REVIEW)
    if review.status != rules.PENDING:
        raise HTTPException(status_code=409, detail=f"This review is already {review.status}. Reload the page.")
    saved = session.get(SavedVideo, review.saved_video_id)
    video = session.get(VideoRow, saved.video_id) if saved else None
    if saved is None or video is None:
        raise HTTPException(status_code=404, detail=NO_REVIEW)
    refusal = review_refusal(current_user.role, review.stage, current_user.id, saved.saved_by_id,
                             review.requested_by_id, own=rules.OWN)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)
    return review, saved, video


@router.post("/reviews/{review_id}/approve")
def approve_video_review(
    review_id: int, current_user: CurrentUser = Depends(require_roles(*REVIEWERS))
) -> dict:
    """Marketing's approval sends the video on to the Director, with the same caption; the Director's approval makes
    it ready to post. Answers the video's review (as GET /videos/saved/{id}/review)."""
    with get_session() as session:
        review, saved, video = _review_context(session, review_id, current_user)
        review.status = rules.APPROVED
        review.reviewed_by_id = current_user.id
        review.reviewed_at = datetime.now(timezone.utc)
        people = rules.creators(saved, review)
        title = f"\"{video.title}\""

        if review.stage == STAGE_MARKETING:
            session.add(VideoReview(saved_video_id=saved.id, stage=STAGE_DIRECTOR, status=rules.PENDING,
                                    caption=review.caption, requested_by_id=review.requested_by_id))
            rules.notify(
                session,
                rules.users_with_roles(session, STAGE_ROLES[STAGE_DIRECTOR], {current_user.id, *people}),
                "review_requested",
                f"Marketing approved the video {title}. It needs the Director's approval.",
                rules.REVIEWER_LINK,
            )
            rules.notify(
                session, people, "review_progress",
                f"Marketing approved the video {title}. It is now with the Director.", rules.creator_link(saved.id),
            )
            action = "approve_video_marketing"
        else:
            rules.notify(
                session, people, "review_approved",
                f"The Director approved the video {title}. It is ready to post on LinkedIn.",
                rules.creator_link(saved.id),
            )
            action = "approve_video_director"
        session.add(
            AuditLog(
                user_id=current_user.id,
                action=action,
                entity_type="video",
                entity_id=str(video.id),
                details={"saved_video_id": saved.id, "review_id": review.id},
            )
        )
        session.flush()
        return rules.review_summary(session, saved)


@router.post("/reviews/{review_id}/reject")
def reject_video_review(
    review_id: int,
    payload: RejectVideoRequest,
    current_user: CurrentUser = Depends(require_roles(*REVIEWERS)),
) -> dict:
    """Sends the video back to whoever saved and sent it, with a comment saying what to change. They edit the caption
    (or have AI write it again) and send it again, starting at Marketing."""
    comment = (payload.note or "").strip()
    if not comment:
        raise HTTPException(status_code=400, detail="Add a comment so the creator knows what to change.")
    if len(comment) > rules.NOTE_MAX_CHARS:
        raise HTTPException(
            status_code=400, detail=f"Keep the comment to {rules.NOTE_MAX_CHARS} characters or fewer."
        )
    with get_session() as session:
        review, saved, video = _review_context(session, review_id, current_user)
        review.status = rules.REJECTED
        review.reviewed_by_id = current_user.id
        review.reviewed_at = datetime.now(timezone.utc)
        review.review_note = comment
        rules.notify(
            session, rules.creators(saved, review), "review_changes_requested",
            f"{rules.STAGE_NAMES[review.stage]} asked for changes to the video \"{video.title}\": {comment}",
            rules.creator_link(saved.id),
        )
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="reject_video_review",
                entity_type="video",
                entity_id=str(video.id),
                details={"saved_video_id": saved.id, "review_id": review.id, "stage": review.stage, "note": comment},
            )
        )
        session.flush()
        return rules.review_summary(session, saved)
