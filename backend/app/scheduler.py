"""Reminds people when a scheduled post or saved video is due.

The app doesn't post to LinkedIn itself (no API access yet), so a schedule is a promise to a person: when the IST
time arrives, whoever scheduled the post (and its owner) gets an in-app notification to go and post it; for a saved
video, whoever scheduled it and whoever saved it. Runs as a small loop inside the API process. Each due post or video
is claimed with one atomic UPDATE, so even two API processes can't send the same reminder twice.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from sqlalchemy import text, update

from app.db.models import Notification, Post, SavedVideo
from app.db.models import Topic as TopicRow
from app.db.models import Video as VideoRow
from app.db.session import get_session
from app.workflow import IST

logger = logging.getLogger(__name__)

CHECK_EVERY_SECONDS = 60


def due_message(topic_name: str | None, platform_name: str, when_utc: datetime) -> str:
    when = when_utc.astimezone(IST)
    label = f"\"{topic_name}\"" if topic_name else "A scheduled post"
    return f"{label} is due on {platform_name}. It was scheduled for {when.day} {when:%b %Y}, {when:%H:%M} IST."


def due_video_message(title: str | None, when_utc: datetime) -> str:
    if when_utc.tzinfo is None:  # a database without time zones (SQLite) gives UTC without saying so
        when_utc = when_utc.replace(tzinfo=timezone.utc)
    when = when_utc.astimezone(IST)
    label = f"The video \"{title}\"" if title else "A scheduled video"
    return f"{label} is due on LinkedIn. It was scheduled for {when.day} {when:%b %Y}, {when:%H:%M} IST."


def notify_due_posts() -> int:
    """Notify for every scheduled post whose time has passed and that hasn't been announced yet. Returns how many."""
    with get_session() as session:
        claimed = session.execute(
            text(
                "update post_platforms set due_notified_at = now() "
                "where status = 'Scheduled' and scheduled_for <= now() and due_notified_at is null "
                "returning post_id, platform_id, scheduled_by_id, scheduled_for"
            )
        ).all()
        for post_id, platform_id, scheduled_by_id, scheduled_for in claimed:
            post = session.get(Post, post_id)
            topic = session.get(TopicRow, post.topic_id) if post and post.topic_id else None
            platform_name = session.execute(text("select name from platforms where id = :i"), {"i": platform_id}).scalar()
            message = due_message(topic.topic_name if topic else None, platform_name or "LinkedIn", scheduled_for)
            recipients = {uid for uid in (scheduled_by_id, post.owner_id if post else None) if uid}
            for user_id in recipients:
                session.add(Notification(user_id=user_id, type="post_due", message=message, link="/approved"))
        return len(claimed)


def notify_due_videos(now: datetime | None = None) -> int:
    """Notify for every scheduled saved video whose time has passed, that isn't posted yet and hasn't been announced.
    The link opens the video's Preview, where Post on LinkedIn is. Returns how many."""
    now = now or datetime.now(timezone.utc)
    with get_session() as session:
        claimed = session.execute(
            update(SavedVideo)
            .where(
                SavedVideo.scheduled_for.is_not(None),
                SavedVideo.scheduled_for <= now,
                SavedVideo.due_notified_at.is_(None),
                SavedVideo.posted_at.is_(None),
                SavedVideo.status == "ready",
            )
            .values(due_notified_at=now)
            .returning(SavedVideo.id, SavedVideo.video_id, SavedVideo.scheduled_by_id, SavedVideo.saved_by_id,
                       SavedVideo.scheduled_for)
        ).all()
        for saved_id, video_id, scheduled_by_id, saved_by_id, scheduled_for in claimed:
            video = session.get(VideoRow, video_id)
            message = due_video_message(video.title if video else None, scheduled_for)
            for user_id in dict.fromkeys(u for u in (scheduled_by_id, saved_by_id) if u):
                session.add(Notification(user_id=user_id, type="post_due", message=message,
                                         link=f"/saved-videos?open={saved_id}"))
        return len(claimed)


def start() -> threading.Event:
    """Starts the reminder loop in a daemon thread. Set the returned event to stop it."""
    stop = threading.Event()

    def loop() -> None:
        while not stop.wait(CHECK_EVERY_SECONDS):
            for check, what in ((notify_due_posts, "post"), (notify_due_videos, "video")):
                try:
                    count = check()
                    if count:
                        logger.info("Sent %d due-%s reminder(s).", count, what)
                except Exception:  # never let a database hiccup kill the loop
                    logger.exception("Due-%s reminder check failed; will try again.", what)

    threading.Thread(target=loop, name="due-post-reminders", daemon=True).start()
    return stop
