"""The review of a saved video's LinkedIn caption before it is posted (Marketing team, 18 Dec 2026), with the same two
stages as a post version (app/workflow.py): Marketing (a Marketing Head or an Admin), then the Director (a Director or
an Admin).

1. Someone saves a video (its transcript is read then: app/video_saves.py), opens its Preview, has AI write the
   caption from the transcript (app/video_captions.py), edits it and sends it for approval: a `marketing` row in
   video_reviews with the caption exactly as sent.
2. Marketing approves: a `director` row follows with the same caption. The Director approves: the video is ready to
   post, and only then can someone schedule it (a reminder at an IST time, as for an approved post: app/scheduler.py)
   or post it on LinkedIn and confirm it here (mark-posted), with the approved caption.
3. A reviewer who asks for changes says what to change; the video goes back to draft with that comment, and sending it
   again starts at Marketing.

Nobody reviews a video they saved or sent for approval. While a review is open, and once the caption is approved, it
is locked: AI can't write it again.

Where a saved video is (review_stage): draft | marketing_review | director_review | ready_to_post | scheduled |
posted. The rules are plain functions; the endpoints are in app/routers/video_reviews.py (review) and
app/routers/videos.py (schedule, mark-posted).
"""
from __future__ import annotations

from datetime import datetime

from app import video_captions
from app.db.models import Notification, SavedVideo, User, VideoReview
from app.workflow import STAGE_DIRECTOR, STAGE_MARKETING

DRAFT = "draft"  # never sent for approval, or sent back with changes requested
MARKETING_REVIEW = "marketing_review"
DIRECTOR_REVIEW = "director_review"
READY_TO_POST = "ready_to_post"  # the Director approved the caption
SCHEDULED = "scheduled"  # approved, with a time to post it (a reminder; a person posts it)
POSTED = "posted"
POSTABLE = (READY_TO_POST, SCHEDULED)  # can be scheduled, or posted and confirmed

PENDING, APPROVED, REJECTED = "pending", "approved", "rejected"

IN_REVIEW = "in_review"  # the Saved videos page's filter for both review stages

CAPTION_MAX_CHARS = 3000  # LinkedIn's limit for a post's text
NOTE_MAX_CHARS = 500  # a reviewer's comment

OWN = "a video you saved or sent for approval"  # review_refusal's sentence

REVIEWER_LINK = "/video-approvals"
STAGE_NAMES = {STAGE_MARKETING: "Marketing", STAGE_DIRECTOR: "The Director"}  # who asked for changes


def review_stage(posted: bool, latest: VideoReview | None, scheduled: bool = False) -> str:
    """Where a saved video is, from whether it was posted, its newest review row and whether it has a time to post."""
    if posted:
        return POSTED
    if latest is None:
        return DRAFT
    if latest.status == PENDING:
        return DIRECTOR_REVIEW if latest.stage == STAGE_DIRECTOR else MARKETING_REVIEW
    if latest.status == APPROVED and latest.stage == STAGE_DIRECTOR:
        return SCHEDULED if scheduled else READY_TO_POST
    return DRAFT


def stage_of(saved: SavedVideo, latest: VideoReview | None) -> str:
    """review_stage of this saved video."""
    return review_stage(saved.posted_at is not None, latest, scheduled=saved.scheduled_for is not None)


def changes_requested(stage: str, latest: VideoReview | None) -> bool:
    """True while the video is back in draft because a reviewer asked for changes."""
    return stage == DRAFT and latest is not None and latest.status == REJECTED


def saved_state(status: str, stage: str) -> str:
    """The Saved videos page's state of one saved video: saving | failed while its file isn't saved, else draft |
    in_review | ready_to_post | scheduled | posted."""
    if status != "ready":
        return status
    return IN_REVIEW if stage in (MARKETING_REVIEW, DIRECTOR_REVIEW) else stage


def stage_words(stage: str) -> str:
    """The review stage as a sentence part: "in Marketing review"."""
    return {
        MARKETING_REVIEW: "in Marketing review",
        DIRECTOR_REVIEW: "in Director review",
        READY_TO_POST: "approved and ready to post",
        SCHEDULED: "approved and scheduled",
        POSTED: "already posted on LinkedIn",
    }.get(stage, "a draft")


def caption_lock(stage: str) -> str | None:
    """Why the caption can't be written again now (a plain sentence), or None."""
    if stage in (MARKETING_REVIEW, DIRECTOR_REVIEW):
        return (f"The caption is {stage_words(stage)}, so it can't be rewritten now. A reviewer can send it back to "
                "you with changes.")
    if stage in POSTABLE:
        return "The caption is approved, so it can't change now."
    if stage == POSTED:
        return "This video is already posted on LinkedIn, so its caption can't change."
    return None


# ------------------------------------------------------------------------------------------------- database

def latest_reviews(session, saved_ids: list[int]) -> dict[int, VideoReview]:
    """The newest review row of each of these saved videos (none for a video never sent)."""
    if not saved_ids:
        return {}
    rows = (
        session.query(VideoReview)
        .filter(VideoReview.saved_video_id.in_(saved_ids))
        .order_by(VideoReview.id)
        .all()
    )
    return {r.saved_video_id: r for r in rows}


def latest_review(session, saved_id: int) -> VideoReview | None:
    return (
        session.query(VideoReview)
        .filter(VideoReview.saved_video_id == saved_id)
        .order_by(VideoReview.id.desc())
        .first()
    )


def creators(saved: SavedVideo, review: VideoReview | None) -> list[int]:
    """Who hears about the review: whoever saved the video and whoever sent it for approval."""
    return [u for u in dict.fromkeys((saved.saved_by_id, review.requested_by_id if review else None)) if u]


def users_with_roles(session, roles: tuple[str, ...], exclude: set[int | None]) -> list[int]:
    return [uid for (uid,) in session.query(User.id).filter(User.role.in_(roles)) if uid not in exclude]


def notify(session, user_ids, type_: str, message: str, link: str) -> None:
    """One in-app notification per distinct user."""
    for user_id in dict.fromkeys(u for u in user_ids if u):
        session.add(Notification(user_id=user_id, type=type_, message=message, link=link))


def creator_link(saved_id: int) -> str:
    """Opens the video's Preview on the Saved videos page."""
    return f"/saved-videos?open={saved_id}"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def current_caption(session, saved: SavedVideo, latest: VideoReview | None, names: dict[int, str]) -> dict | None:
    """The caption the Preview shows: the one sent for approval, unless AI wrote a new one after the video was sent
    back (Write again); for a video never sent, the newest one AI wrote. None when there is none yet. `source`: ai
    (with `from` and `note`: where AI wrote it from, or that
    a person edited it) | sent. `previous`: the text it replaced, for Undo. `not_in_video`: its words that aren't from
    the video."""
    written = video_captions.latest_in(session, saved.video_id)
    if written is not None and (latest is None or (
        latest.status == REJECTED and written.get("after_review_id") == latest.id
    )):
        return {"text": written["text"], "source": "ai", "from": written["from"], "note": written["note"],
                "written_at": written["written_at"], "written_by": written["written_by"],
                "previous": written["previous"], "not_in_video": written["not_in_video"]}
    if latest is None:
        return None
    return {"text": latest.caption, "source": "sent", "from": None, "note": None,
            "written_at": _iso(latest.requested_at), "written_by": names.get(latest.requested_by_id), "previous": None,
            "not_in_video": video_captions.marks_in(session, saved.video_id, latest.caption or "")}


def history_item(review: VideoReview, names: dict[int, str]) -> dict:
    return {
        "id": review.id,
        "stage": review.stage,
        "status": review.status,
        "requested_by": names.get(review.requested_by_id),
        "requested_at": _iso(review.requested_at),
        "reviewed_by": names.get(review.reviewed_by_id) if review.reviewed_by_id else None,
        "reviewed_at": _iso(review.reviewed_at),
        "review_note": review.review_note,
    }


def review_summary(session, saved: SavedVideo) -> dict:
    """Everything the Preview needs about the video's review: its stage, the caption to show, the reviewer's comment
    when sent back, why the caption is locked (if it is), when it is scheduled to be posted and the review history,
    newest first."""
    rows = (
        session.query(VideoReview)
        .filter(VideoReview.saved_video_id == saved.id)
        .order_by(VideoReview.id.desc())
        .all()
    )
    latest = rows[0] if rows else None
    user_ids = {u for r in rows for u in (r.requested_by_id, r.reviewed_by_id) if u} | (
        {saved.scheduled_by_id} if saved.scheduled_by_id else set()
    )
    names = dict(session.query(User.id, User.name).filter(User.id.in_(user_ids)).all()) if user_ids else {}
    stage = stage_of(saved, latest)
    sent_back = changes_requested(stage, latest)
    return {
        "saved_video_id": saved.id,
        "stage": stage,
        "changes_requested": sent_back,
        "comment": {
            "note": latest.review_note,
            "stage": latest.stage,
            "by": names.get(latest.reviewed_by_id),
            "at": _iso(latest.reviewed_at),
        } if sent_back else None,
        "caption": current_caption(session, saved, latest, names),
        "caption_locked": caption_lock(stage),
        "file_ready": saved.status == "ready",
        "scheduled_for": _iso(saved.scheduled_for) if stage == SCHEDULED else None,
        "scheduled_by": names.get(saved.scheduled_by_id) if stage == SCHEDULED else None,
        "history": [history_item(r, names) for r in rows],
    }

