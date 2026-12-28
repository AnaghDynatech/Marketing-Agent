"""What happens when a scheduled post or saved video is due.

A scheduled LinkedIn post is published by the app at its IST time (app/linkedin_posting.py), whoever scheduled it,
and they and the post's owner are told. When it can't be, whoever scheduled it and its owner get a reminder to post it
by hand, with the reason: LinkedIn isn't set up or ready (say the token expired), publishing failed or wasn't
confirmed, or the app was off at the time (more than AUTO_POST_GRACE late).

A scheduled saved video is posted the same way (app/linkedin_video_posting.py): the upload runs in the background,
which tells whoever scheduled and saved it how it ended (with the reminder and the reason when it didn't post it). When
it can't start, they get the reminder at once, with the reason.

Two minutes after its time, the Assistant says in the chat it was scheduled from whether it went out
(agent/schedule_check.py).

Runs as a small loop inside the API process. Each due post or video is claimed with one atomic UPDATE, so even two API
processes can't handle it twice.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy import update

from app.db.models import Notification, Platform, Post, PostPlatform, SavedVideo, User
from app.db.models import Topic as TopicRow
from app.db.models import Video as VideoRow
from app.db.session import get_session
from app.workflow import IST, SCHEDULED

logger = logging.getLogger(__name__)

CHECK_EVERY_SECONDS = 60
AUTO_POST_GRACE = timedelta(minutes=10)  # later than this (the app was off), a person posts it instead


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def due_message(topic_name: str | None, platform_name: str, when_utc: datetime) -> str:
    when = _utc(when_utc).astimezone(IST)
    label = f"\"{topic_name}\"" if topic_name else "A scheduled post"
    return f"{label} is due on {platform_name}. It was scheduled for {when.day} {when:%b %Y}, {when:%H:%M} IST."


def due_video_message(title: str | None, when_utc: datetime) -> str:
    if when_utc.tzinfo is None:  # a database without time zones (SQLite) gives UTC without saying so
        when_utc = when_utc.replace(tzinfo=timezone.utc)
    when = when_utc.astimezone(IST)
    label = f"The video \"{title}\"" if title else "A scheduled video"
    return f"{label} is due on LinkedIn. It was scheduled for {when.day} {when:%b %Y}, {when:%H:%M} IST."


def _publish_or_reason(post_id: int, platform_name: str, scheduled_by: User | None, late: timedelta) -> str | None:
    """Publishes the due post when it was meant to publish by itself. None when it was posted; otherwise why not, as a
    sentence for the reminder ("" when it was never meant to publish by itself)."""
    from app import linkedin, linkedin_posting  # here, so the reminder loop doesn't load the content router at import

    if platform_name != "LinkedIn" or scheduled_by is None:
        return ""
    if linkedin.linkedin_settings() is None:
        return ""
    if late > AUTO_POST_GRACE:
        return "The app was off at the scheduled time, so it didn't post it by itself."
    state = linkedin.status()
    if not state["can_post"]:
        return f"The app couldn't post it by itself. {state.get('message') or ''}".strip()
    try:
        outcome = linkedin_posting.publish(post_id, scheduled_by.id, scheduled=True)
    except linkedin_posting.PublishRefused as exc:
        return f"The app couldn't post it by itself. {exc.message}"
    if outcome.state == "posted":
        return None
    if outcome.state == "unknown":
        return ("The app tried to post it, but LinkedIn didn't confirm it. Check LinkedIn first; if it's there, use "
                "Mark as posted with its link.")
    return f"The app couldn't post it by itself. {outcome.message}"


def notify_due_posts(now: datetime | None = None) -> int:
    """Handles every scheduled post whose time has passed and that hasn't been handled yet: publishes it when it was
    meant to publish by itself, otherwise (or when that fails) sends the reminder. Returns how many."""
    now = now or datetime.now(timezone.utc)
    with get_session() as session:  # claimed and committed first, so a slow publish can't be repeated
        claimed = session.execute(
            update(PostPlatform)
            .where(
                PostPlatform.status == SCHEDULED,
                PostPlatform.scheduled_for <= now,
                PostPlatform.due_notified_at.is_(None),
            )
            .values(due_notified_at=now)
            .returning(PostPlatform.post_id, PostPlatform.platform_id, PostPlatform.scheduled_by_id,
                       PostPlatform.scheduled_for)
        ).all()

    for post_id, platform_id, scheduled_by_id, scheduled_for in claimed:
        with get_session() as session:
            platform = session.get(Platform, platform_id)
            platform_name = platform.name if platform else "LinkedIn"
            scheduled_by = session.get(User, scheduled_by_id) if scheduled_by_id else None
            if scheduled_by is not None:
                session.expunge(scheduled_by)
        try:
            reason = _publish_or_reason(post_id, platform_name, scheduled_by, now - _utc(scheduled_for))
        except Exception:  # never lose the reminder because publishing broke
            logger.exception("Publishing scheduled post %s failed", post_id)
            reason = "The app couldn't post it by itself because of an error."
        if reason is None:
            continue  # published; app/linkedin_posting.py told whoever scheduled it and the owner
        with get_session() as session:
            post = session.get(Post, post_id)
            topic = session.get(TopicRow, post.topic_id) if post and post.topic_id else None
            message = due_message(topic.topic_name if topic else None, platform_name, scheduled_for)
            if reason:
                message = f"{message} {reason}"
            for user_id in dict.fromkeys(u for u in (scheduled_by_id, post.owner_id if post else None) if u):
                session.add(Notification(user_id=user_id, type="post_due", message=message, link="/approved"))
    return len(claimed)


def _start_video_or_reason(saved_id: int, scheduled_by_id: int | None, late: timedelta) -> str | None:
    """Starts posting the due video on LinkedIn when it was meant to post by itself. None when it started (the
    background upload tells people how it ended); otherwise why not, as a sentence for the reminder ("" when it was
    never meant to post by itself)."""
    from app import linkedin, linkedin_video_posting  # here, so the reminder loop doesn't load the routers at import
    from app.linkedin_posting import PublishRefused

    if scheduled_by_id is None or linkedin.linkedin_settings() is None:
        return ""
    if late > AUTO_POST_GRACE:
        return "The app was off at the scheduled time, so it didn't post it by itself."
    state = linkedin.status()
    if not state["can_post"]:
        return f"The app couldn't post it by itself. {state.get('message') or ''}".strip()
    try:
        linkedin_video_posting.start(saved_id, scheduled_by_id, scheduled=True)
    except PublishRefused as exc:
        return f"The app couldn't post it by itself. {exc.message}"
    return None


def notify_due_videos(now: datetime | None = None) -> int:
    """Handles every scheduled saved video whose time has passed, that isn't posted yet and hasn't been handled: starts
    posting it on LinkedIn when it was meant to post by itself, otherwise (or when that can't start) sends the reminder
    to whoever scheduled and saved it. The reminder's link opens the video's Preview. Returns how many."""
    now = now or datetime.now(timezone.utc)
    with get_session() as session:  # claimed and committed first, so a slow start can't be repeated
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
        try:
            reason = _start_video_or_reason(saved_id, scheduled_by_id, now - _utc(scheduled_for))
        except Exception:  # never lose the reminder because posting broke
            logger.exception("Posting scheduled video %s failed", saved_id)
            reason = "The app couldn't post it by itself because of an error."
        if reason is None:
            continue  # started; app/linkedin_video_posting.py tells them how it ends
        with get_session() as session:
            video = session.get(VideoRow, video_id)
            message = due_video_message(video.title if video else None, scheduled_for)
            if reason:
                message = f"{message} {reason}"
            for user_id in dict.fromkeys(u for u in (scheduled_by_id, saved_by_id) if u):
                session.add(Notification(user_id=user_id, type="post_due", message=message,
                                         link=f"/saved-videos?open={saved_id}"))
    return len(claimed)


def tell_in_chats() -> int:
    from agent import schedule_check  # here, as the Assistant's code imports the app's

    return schedule_check.tell_in_chats()


def start() -> threading.Event:
    """Starts the reminder loop in a daemon thread. Set the returned event to stop it."""
    stop = threading.Event()

    def loop() -> None:
        while not stop.wait(CHECK_EVERY_SECONDS):
            for check, what in ((notify_due_posts, "due post(s) handled"), (notify_due_videos, "due video(s) handled"),
                                (tell_in_chats, "chat(s) told how a scheduled time went")):
                try:
                    count = check()
                    if count:
                        logger.info("Scheduler: %d %s.", count, what)
                except Exception:  # never let a database hiccup kill the loop
                    logger.exception("Scheduler check failed (%s); will try again.", what)

    threading.Thread(target=loop, name="due-post-reminders", daemon=True).start()
    return stop
