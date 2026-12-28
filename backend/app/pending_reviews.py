"""What is waiting for approval, for one person: the posts and videos waiting at the stage they review (Marketing Head:
Marketing; Director: Director; Admin: both), and the ones they sent themselves that wait for someone else, whatever
their role. The Assistant's pending requests card reads it (agent/tools/reviews.py), and the page reads it again to show
what is still waiting (GET /reviews/pending). It only reads; people approve in the previews or on the approvals pages.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import or_

from app.db.models import ApprovalRequest, Platform, Post, PostVersion, SavedVideo, Topic, User, Video, VideoReview
from app.workflow import another_version_approved, stages_for_role

PENDING = "pending"
POST, VIDEO = "post", "video"


def _iso(when: datetime | None) -> str | None:
    if when is None:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).isoformat()  # SQLite gives naive UTC


def _mine(model, stages: list[str], user_id: int):
    """Open requests at the person's stages, or sent by them."""
    return model.status == PENDING, or_(model.stage.in_(stages), model.requested_by_id == user_id)


def approved_versions(session, post_ids: set[int]) -> dict[tuple[int, int], list[int]]:
    """The approved version numbers of these posts, by (post id, platform id), in one query."""
    approved: dict[tuple[int, int], list[int]] = {}
    if post_ids:
        for post_id, platform_id, number in session.query(
            PostVersion.post_id, PostVersion.platform_id, PostVersion.version_number
        ).filter(PostVersion.is_approved.is_(True), PostVersion.post_id.in_(post_ids)):
            approved.setdefault((post_id, platform_id), []).append(number)
    return approved


def approve_blocked(approved: dict[tuple[int, int], list[int]], r: ApprovalRequest) -> str | None:
    """Why Approve would be refused (another version of the post is already approved); sending it back still works."""
    refusal = another_version_approved(approved.get((r.post_id, r.platform_id), []), r.version_number)
    return f"{refusal} Send this version back instead." if refusal else None


def pending_for(session, user_id: int, role: str) -> list[dict[str, Any]]:
    """The open requests this person reviews or sent, newest first. for_me: it waits for their review (their own ones
    too, when they review that stage); otherwise they sent it and someone else reviews it now.
    approve_blocked: why Approve would be refused; sending it back still works."""
    stages = stages_for_role(role)
    posts = (
        session.query(ApprovalRequest, Topic.topic_name, Platform.name, PostVersion.caption, User.name)
        .join(Post, Post.id == ApprovalRequest.post_id)
        .outerjoin(Topic, Topic.id == Post.topic_id)
        .outerjoin(Platform, Platform.id == ApprovalRequest.platform_id)
        .outerjoin(PostVersion, (PostVersion.post_id == ApprovalRequest.post_id)
                   & (PostVersion.platform_id == ApprovalRequest.platform_id)
                   & (PostVersion.version_number == ApprovalRequest.version_number))
        .outerjoin(User, User.id == ApprovalRequest.requested_by_id)
        .filter(*_mine(ApprovalRequest, stages, user_id))
        .all()
    )
    videos = (
        session.query(VideoReview, Video, User.name)
        .join(SavedVideo, SavedVideo.id == VideoReview.saved_video_id)
        .join(Video, Video.id == SavedVideo.video_id)
        .outerjoin(User, User.id == VideoReview.requested_by_id)
        .filter(*_mine(VideoReview, stages, user_id))
        .all()
    )

    approved = approved_versions(session, {r.post_id for r, *_rest in posts})

    def item(request, sender: str | None, **rest: Any) -> dict[str, Any]:
        return {
            "request_id": request.id,
            "stage": request.stage,
            "for_me": request.stage in stages,
            "requested_by": sender or "Unknown",
            "requested_at": _iso(request.requested_at),
            **rest,
        }

    out = [
        item(r, sender, kind=POST, post_id=r.post_id, video_id=None, version_number=r.version_number,
             platform=platform, title=topic or "(topic removed)", caption=caption or "",
             approve_blocked=approve_blocked(approved, r))
        for r, topic, platform, caption, sender in posts
    ] + [
        item(r, sender, kind=VIDEO, post_id=None, video_id=video.id, version_number=None, platform=None,
             title=video.title, caption=r.caption or "", approve_blocked=None)
        for r, video, sender in videos
    ]
    return sorted(out, key=lambda i: (i["requested_at"] or "", i["request_id"]), reverse=True)
