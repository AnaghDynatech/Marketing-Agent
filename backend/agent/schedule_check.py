"""Two minutes after the time of a post or video that was scheduled from a chat, the Assistant looks whether it went out
and says so in that chat (the user's wish, 28 Dec 2026).

The app's own scheduler does the posting (app/scheduler.py) and runs this check in the same loop, every minute. No model
is asked: the message is written from the app's records, so it can't be wrong about them. Which chat it was is in the
Activity log's row for the scheduling (agent/acting.py stamps it). Something scheduled on a page instead has no chat: the
bell tells about that, as before.

It waits, and looks again a minute later, while LinkedIn is still being asked, while a reply is being written in the
chat, or while the chat waits for an answer or a go-ahead. Each time is told once: the message carries it in its meta.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import literal, union_all

from agent import store
from agent.acting import VIA_ASSISTANT
from agent.runs import run_manager
from agent.tools.posting import ist
from app.db.models import (
    AgentConversation, AgentMessage, AuditLog, Notification, Platform, Post, PostPlatform, SavedVideo, Topic, Video,
)
from app.workflow import ATTEMPT_SENDING, ATTEMPT_UNKNOWN, IST, attempt_state

log = logging.getLogger(__name__)

CHECK_AFTER = timedelta(minutes=2)
LOOK_BACK = timedelta(hours=24)  # the app was off, or the chat waited for an answer: later than this it is old news
ON_TIME = timedelta(minutes=10)  # posted later than this, it was a person after all
NO_RECORD_AFTER = timedelta(minutes=10)  # the app stopped between taking the post up and posting it
PLATFORM = "LinkedIn"
POST, VIDEO = "post", "video"

# Told already, or nobody to tell: not looked at again while the app runs. (kind, id, time)
_settled: set[tuple[str, int, datetime]] = set()


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _due(session, now: datetime) -> list[tuple[str, int, datetime]]:
    """What was scheduled for a time that passed at least two minutes ago, in one small query."""
    span = (now - LOOK_BACK, now - CHECK_AFTER)
    posts = (
        session.query(literal(POST).label("kind"), PostPlatform.post_id.label("id"), PostPlatform.scheduled_for.label("at"))
        .join(Platform, Platform.id == PostPlatform.platform_id)
        .filter(Platform.name == PLATFORM, PostPlatform.scheduled_for.between(*span))
    )
    videos = session.query(literal(VIDEO), SavedVideo.id, SavedVideo.scheduled_for).filter(
        SavedVideo.scheduled_for.between(*span)
    )
    return [(kind, id_, _utc(at)) for kind, id_, at in session.execute(union_all(posts.statement, videos.statement))]


def _scheduled_in(session, kind: str, entity_id: int) -> int | None:
    """The chat the time was set in: the latest scheduling decides. None when that was on a page."""
    details = (
        session.query(AuditLog.details)
        .filter(AuditLog.action == f"schedule_{kind}", AuditLog.entity_type == kind, AuditLog.entity_id == str(entity_id))
        .order_by(AuditLog.id.desc()).limit(1).scalar()
    ) or {}
    return details.get("chat_id") if details.get("via") == VIA_ASSISTANT else None


def _reason(session, due_text: str, user_id: int | None, since: datetime) -> str | None:
    """Why the app didn't post it, from the reminder it sent then ("" when it gave none); None when it sent none."""
    rows = (
        session.query(Notification.message)
        .filter(Notification.user_id == user_id, Notification.type == "post_due", Notification.created_at >= since)
        .order_by(Notification.id.desc())
    )
    return next((text[len(due_text):].strip() for (text,) in rows if text.startswith(due_text)), None)


def _went_out(what: str, at: datetime, posted_at: datetime, url: str | None) -> str:
    link = f" [View it on LinkedIn]({url})" if url else ""
    on_time = ", as scheduled" if posted_at - at <= ON_TIME else ""
    return f"I checked: {what} is on LinkedIn. It was posted at {posted_at.astimezone(IST):%H:%M} IST{on_time}.{link}"


def _not_confirmed(what: str, at: datetime, page: str) -> str:
    return (f"I checked: LinkedIn didn't confirm {what}, so it may or may not be there. It was scheduled for {ist(at)}. "
            f"Look on LinkedIn first. If it is there, use Mark as posted with its link on the {page} page; if it isn't, "
            "post it again there.")


def _did_not(what: str, at: datetime, reason: str, say: str, page: str) -> str:
    return (f"I checked: {what} is **not on LinkedIn**. It was scheduled for {ist(at)}. {reason} To post it now, say "
            f"“{say}”, or use the {page} page.")


def _outcome(session, kind: str, id_: int, at: datetime, now: datetime) -> tuple[str | None, bool]:
    """(what to say, whether there is nothing to say). Neither yet: look again later."""
    from app.linkedin_posting import latest_attempt  # here: the scheduler loads this before the routers
    from app.linkedin_video_posting import attempt_view
    from app.linkedin_video_posting import latest_attempt as latest_video_attempt
    from app.scheduler import due_message, due_video_message

    if kind == POST:
        row = session.query(PostPlatform).join(Platform, Platform.id == PostPlatform.platform_id).filter(
            PostPlatform.post_id == id_, Platform.name == PLATFORM).one()
        post = session.get(Post, id_)
        topic = session.get(Topic, post.topic_id) if post.topic_id else None
        title, shown = topic.topic_name if topic else None, id_
        due_text = due_message(title, PLATFORM, at)
        tried = latest_attempt(session, row.id)
        state = attempt_state(tried.state, tried.attempted_at) if tried else None
        say, page = f"Publish post {id_} on LinkedIn now", "Approved"
    else:
        row = session.get(SavedVideo, id_)
        video = session.get(Video, row.video_id)
        title, shown = video.title, video.id
        due_text = due_video_message(title, at)
        tried = latest_video_attempt(session, id_)
        state = (attempt_view(tried) or {}).get("state")
        say, page = f"Post video {video.id} on LinkedIn now", "Saved videos"
    what = f"{kind} {shown}" + (f" (“{title}”)" if title else "")

    if row.posted_at is not None:
        if _utc(row.posted_at) < at:  # someone posted it before its time: they know
            return None, True
        return _went_out(what, at, _utc(row.posted_at), row.post_url), False
    if tried is None or _utc(tried.attempted_at) < at:
        state = None  # a try from before
    if state == ATTEMPT_SENDING:
        return None, False
    if state == ATTEMPT_UNKNOWN:
        return _not_confirmed(what, at, page), False
    reason = _reason(session, due_text, row.scheduled_by_id, at)
    if reason is None:
        if row.due_notified_at is None or now - _utc(row.due_notified_at) < NO_RECORD_AFTER:
            return None, False  # the scheduler is on it
        reason = "The app has no record of how it ended; it may have restarted just then."
    reason = reason or "LinkedIn isn't set up in the app, so it has to be posted by hand."
    return _did_not(what, at, reason, say, page), False


def _told(session, chat_id: int, mark: dict[str, Any], at: datetime) -> bool:
    metas = session.query(AgentMessage.meta).filter(
        AgentMessage.conversation_id == chat_id, AgentMessage.role == "assistant", AgentMessage.created_at >= at)
    return any((meta or {}).get("schedule_check") == mark for (meta,) in metas)


def _tell(session, conv: AgentConversation, text: str, mark: dict[str, Any], now: datetime) -> bool:
    """Adds the message at the end of the chat. False when the chat moved on meanwhile: the next look tries again."""
    leaf = conv.current_leaf_id
    message = AgentMessage(
        conversation_id=conv.id, parent_id=leaf, role="assistant", content=[{"type": "text", "text": text}],
        status="complete", meta={"schedule_check": mark}, created_at=now,
    )
    session.add(message)
    session.flush()
    moved = session.query(AgentConversation).filter(
        AgentConversation.id == conv.id, AgentConversation.current_leaf_id == leaf
    ).update({AgentConversation.current_leaf_id: message.id, AgentConversation.updated_at: now}, synchronize_session=False)
    if not moved:
        session.delete(message)
    return bool(moved)


def _look(kind: str, id_: int, at: datetime, now: datetime) -> tuple[bool, bool]:
    """(settled, told)."""
    with store.get_session() as s:
        entity_id = id_ if kind == POST else s.get(SavedVideo, id_).video_id
        chat_id = _scheduled_in(s, kind, entity_id)
        conv = s.get(AgentConversation, chat_id) if chat_id else None
        if conv is None:
            return True, False
        mark = {"kind": kind, "id": entity_id, "scheduled_for": at.isoformat()}
        if _told(s, conv.id, mark, at):
            return True, False
        leaf = s.get(AgentMessage, conv.current_leaf_id) if conv.current_leaf_id else None
        if run_manager.active_run(conv.id) is not None or (leaf is not None and leaf.status == "pending"):
            return False, False
        text, nothing = _outcome(s, kind, id_, at, now)
        if nothing:
            return True, False
        told = text is not None and _tell(s, conv, text, mark, now)
        return told, told


def tell_in_chats(now: datetime | None = None) -> int:
    """Looks at everything whose time passed two minutes ago and tells the chats it was scheduled in. Returns how many
    messages it wrote."""
    now = now or datetime.now(timezone.utc)
    with store.get_session() as s:
        due = [d for d in _due(s, now) if d not in _settled]
    written = 0
    for item in due:
        try:
            settled, told = _look(*item, now)
        except Exception:  # noqa: BLE001 - one that breaks must not keep the others from being told
            log.exception("Could not check the scheduled %s %s", item[0], item[1])
            continue
        if settled:
            _settled.add(item)
        written += told
    return written
