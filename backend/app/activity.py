"""The Admin's Activity log (the user's request, 22 Dec 2026): who signed in when, who posted what and when, and
everything else the app records in audit_log, as plain lines.

The rows are written where things happen (AuditLog(...) across the routers); this module only reads them. A posting
row stores the item's title when it is written, so the log can still name an item that was deleted later. Older rows
without one look up the item's current title, or say it was deleted.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import and_, or_

from app.db.models import AuditLog, Post, SavedVideo, User
from app.db.models import Topic as TopicRow
from app.db.models import Video as VideoRow
from app.workflow import IST
from content_agent.citations import FILES_RECORD_ACTION as POST_FILES
from content_agent.citations import RECORD_ACTION as VERSION_CITATIONS
from app.topic_picks import PICK_ACTIONS
from research_agent.cache import TOPIC_SOURCES_ACTION

PAGE_SIZE = 50

# Rows that keep data rather than record something someone did: where each line of a version comes from, the
# sources a topic is built from, the files from an Assistant chat a post is made from, and the topics each person
# selected (private to them). The first three are written alongside
# "Wrote a post", "Edited a post with AI" or a research run, which the log shows, so the log leaves them out.
DATA_ACTIONS = (VERSION_CITATIONS, TOPIC_SOURCES_ACTION, POST_FILES, *PICK_ACTIONS)

SIGN_IN_ACTIONS = ("sign_in", "microsoft_sign_in", "sign_in_failed")
POSTING_ACTIONS = (
    "publish_post", "publish_post_failed", "publish_post_unknown", "mark_posted", "schedule_post", "unschedule_post",
    "remove_from_linkedin", "content_delete",
    "publish_video", "publish_video_failed", "publish_video_unknown", "mark_video_posted", "schedule_video",
    "unschedule_video", "remove_video_from_linkedin", "delete_saved_video",
)
# Changes to the Assistant's notebook (agent/notebook.py), by a person or by the Assistant in someone's chat.
NOTE_ACTIONS = ("assistant_note_added", "assistant_note_changed", "assistant_note_archived")
# Changes to the content settings (app/content_rules.py), listed with the notes.
SETTING_ACTIONS = ("content_setting_changed",)
# "assistant": everything the Assistant did in someone's chat (rows stamped by agent/acting.py, and its notes).
KINDS = {"all": None, "sign_ins": SIGN_IN_ACTIONS, "posting": POSTING_ACTIONS, "notes": NOTE_ACTIONS + SETTING_ACTIONS,
         "assistant": None}
BY_ASSISTANT = " (by the Assistant)"
NOTE_KIND_NAMES = {
    "rule": "Rule", "preference": "Preference", "decision": "Decision", "fact": "Fact", "glossary": "Name or term",
    "open_question": "Open question", "content_rule": "Content rule", "content_angle": "Content angle",
}
NOTE_FIELD_NAMES = {"title": "title", "content": "text", "kind": "kind", "status": "status"}

# Plain lines for actions that need no details to describe.
_PLAIN = {
    "sign_in": "Signed in with email and password",
    "mark_posted": "Marked as posted (posted by hand)",
    "unschedule_post": "Took the schedule off",
    "mark_video_posted": "Marked the video as posted (posted by hand)",
    "unschedule_video": "Took the video's schedule off",
    "publish_video_unknown": "Published the video on LinkedIn, but LinkedIn didn't confirm it",
    "choose_version": "Asked for a version to be approved",
    "unchoose_version": "Took back a version's approval request",
    "submit_for_review": "Sent a post for review",
    "approve_marketing": "Approved a post at Marketing",
    "approve_director": "Approved a post as Director",
    "reject_request": "Sent a post back with comments",
    "content_generate": "Wrote a post",
    "content_regenerate": "Wrote new versions of a post",
    "content_edit_manual": "Edited a post",
    "content_edit_ai": "Edited a post with AI",
    "content_edit_hashtags_in_place": "Edited a post's hashtags",
    "content_delete_version": "Deleted a version of a post",
    "generate_image": "Made an image",
    "render_layers": "Edited an image",
    "inpaint_image": "Edited an image",
    "inpaint_image_fill": "Edited an image",
    "inpaint_image_asset_paste": "Put a brand asset on an image",
    "research_run": "Ran the Research Agent",
    "video_agent_run": "Ran the Video Agent",
    "save_video": "Saved a video",
    "save_video_again": "Saved a video again",
    "save_video_failed": "Saving a video failed",
    "submit_video_for_review": "Sent a video for approval",
    "approve_video_marketing": "Approved a video at Marketing",
    "approve_video_director": "Approved a video as Director",
    "reject_video_review": "Sent a video back with comments",
    "video_caption_written": "Wrote a video caption",
    "video_caption_edited": "Edited a video caption",
    "add_source": "Added a source",
    "update_source": "Changed a source",
    "delete_source": "Deleted a source",
    "import_sources": "Imported sources",
    "asset_upload": "Uploaded a brand asset",
    "asset_delete": "Deleted a brand asset",
}

ROLE_NAMES = {"user": "User", "marketing_head": "Marketing Head", "director": "Director", "admin": "Admin"}

# The steps of posting a saved video on LinkedIn, as a try's `timings` (seconds) name them.
VIDEO_STEP_NAMES = {"upload": "upload", "processing": "LinkedIn processing", "post": "creating the post"}


def seconds_text(seconds: float, space: str = " ") -> str:
    """How long something took: "under 1 s", "36 s", "7 min 28 s", "2 min". `space` goes between a number and its
    unit (a no-break space keeps "2 s" on one line in the Activity log)."""
    total = round(float(seconds))
    if total < 1:
        return f"under 1{space}s"
    if total < 60:
        return f"{total}{space}s"
    minutes, rest = divmod(total, 60)
    return f"{minutes}{space}min {rest}{space}s" if rest else f"{minutes}{space}min"


def _steps(timings: dict, space: str = " ") -> list[str]:
    return [f"{name} {seconds_text(timings[key], space)}" for key, name in VIDEO_STEP_NAMES.items()
            if isinstance(timings.get(key), (int, float))]


def steps_text(timings: dict) -> str:
    """A video try's steps and their times: "upload 6 min 2 s, LinkedIn processing 1 min 24 s, creating the post 2 s"."""
    return ", ".join(_steps(timings))


def timing_lines(timings) -> list[str]:
    """The Details column's lines for a video try: "Took 7 min 28 s", then "Upload 6 min 2 s · LinkedIn processing
    1 min 24 s · Creating the post 2 s" (each number kept with its unit). Nothing for a row from before timings were
    kept."""
    if not isinstance(timings, dict) or not isinstance(timings.get("total"), (int, float)):
        return []
    keep = "\u00a0"
    steps = [step[0].upper() + step[1:] for step in _steps(timings, keep)]
    return [f"Took {seconds_text(timings['total'], keep)}", *([" · ".join(steps)] if steps else [])]


def _ist_text(iso: str | None) -> str | None:
    if not iso:
        return None
    try:
        when = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    when = when.astimezone(IST)
    return f"{when.day} {when:%b %Y}, {when:%H:%M} IST"


def describe(action: str, details: dict | None) -> str:
    """The row as one plain line ("Published on LinkedIn"); "(by the Assistant)" when it acted in someone's chat."""
    line = _describe(action, details)
    if (details or {}).get("via") == "assistant" and action not in NOTE_ACTIONS:  # note lines say it themselves
        line += BY_ASSISTANT
    return line


def by_assistant(details: dict | None) -> bool:
    d = details or {}
    return d.get("via") == "assistant" or d.get("by") == "assistant"


def _describe(action: str, details: dict | None) -> str:
    d = details or {}
    if action == "microsoft_sign_in":
        return "Signed in with Microsoft" + (" for the first time (account added)" if d.get("created") else "")
    if action == "sign_in_failed":
        how = " with Microsoft" if d.get("method") == "microsoft" else ""
        return f"Sign-in{how} failed: {d.get('reason') or 'refused'}"
    if action in ("publish_post", "publish_video"):
        what = "the video" if action == "publish_video" else ""
        if d.get("scheduled"):
            return f"Posted {what + ' ' if what else ''}on LinkedIn at its scheduled time"
        if d.get("already_on_linkedin"):
            return f"Found {what or 'it'} already on LinkedIn, so marked {'it ' if what else ''}as posted"
        return f"Published {what + ' ' if what else ''}on LinkedIn"
    if action in ("publish_post_failed", "publish_video_failed"):
        what = "the video " if action == "publish_video_failed" else ""
        return f"Publishing {what}on LinkedIn{' at its scheduled time' if d.get('scheduled') else ''} failed"
    if action == "publish_post_unknown":
        return "Published on LinkedIn, but LinkedIn didn't confirm it"
    if action in ("schedule_post", "schedule_video"):
        when = _ist_text(d.get("scheduled_for_utc"))
        what = "the video" if action == "schedule_video" else ""
        return f"Scheduled {what + ' ' if what else ''}{'for ' + when if when else 'to post'}"
    if action in ("remove_from_linkedin", "remove_video_from_linkedin"):
        if d.get("removed_on_linkedin"):
            return "Removed from LinkedIn (back in Ready to post)"
        return "Moved back to Ready to post (it was posted by hand)"
    if action == "content_delete":
        if d.get("deleted_on_linkedin"):
            return "Deleted the post, on LinkedIn too"
        if d.get("was_on_linkedin"):
            return "Deleted the post (it was posted by hand, so it may still be on LinkedIn)"
        return "Deleted the post"
    if action == "delete_saved_video":
        if d.get("deleted_on_linkedin"):
            return "Deleted the saved video, on LinkedIn too"
        return "Deleted the saved video" + (" (it had been posted)" if d.get("was_posted") else "")
    if action == "update_user_role":
        old, new = ROLE_NAMES.get(d.get("old_role"), d.get("old_role")), ROLE_NAMES.get(d.get("new_role"), d.get("new_role"))
        return f"Changed a role from {old} to {new}" if old and new else "Changed a role"
    if action in NOTE_ACTIONS:
        verb = {"assistant_note_added": "Added", "assistant_note_changed": "Changed",
                "assistant_note_archived": "Archived"}[action]
        line = f"{verb} a note {'to' if verb == 'Added' else 'in'} the Assistant's notebook"
        return line + (" (done by the Assistant in their chat)" if d.get("by") == "assistant" else "")
    if action in SETTING_ACTIONS:
        label = d.get("label") or "a setting"
        return f"Reset a content rule to its default: {label}" if d.get("reset") else f"Changed a content rule: {label}"
    if action == "content_edit_ai" and (d.get("in_place") or d.get("paragraph")):
        where = [f"paragraph {d['paragraph']}"] if d.get("paragraph") else []
        where += ["in the same version"] if d.get("in_place") else []
        return f"Edited a post with AI ({', '.join(where)})"
    if action in _PLAIN:
        return _PLAIN[action]
    return action.replace("_", " ").strip().capitalize() or "Something happened"


def kind_of(action: str) -> str:
    if action in SIGN_IN_ACTIONS:
        return "sign_in"
    if action in POSTING_ACTIONS:
        return "posting"
    if action in NOTE_ACTIONS or action in SETTING_ACTIONS:
        return "note"
    return "other"


def tone_of(action: str) -> str | None:
    """How the Activity log marks the row: danger for a refusal, warning for an unclear result."""
    if action in ("sign_in_failed", "publish_post_failed", "publish_video_failed", "save_video_failed"):
        return "danger"
    if action in ("publish_post_unknown", "publish_video_unknown"):
        return "warning"
    return None


def _extra(action: str, d: dict) -> list[str]:
    """Short lines for the Details column."""
    out = []
    if action in SIGN_IN_ACTIONS:
        if d.get("email_typed"):
            out.append(f"Email typed: {d['email_typed']}")
        if d.get("ip"):
            out.append(f"From {d['ip']}")
    elif action in ("publish_post_failed", "publish_post_unknown", "publish_video_failed", "publish_video_unknown"):
        if d.get("message"):
            out.append(str(d["message"]))
    if action in ("publish_video", "publish_video_failed", "publish_video_unknown"):
        out.extend(timing_lines(d.get("timings")))
    if action in NOTE_ACTIONS:
        kind = NOTE_KIND_NAMES.get(d.get("kind"), d.get("kind"))
        fields = [NOTE_FIELD_NAMES.get(f, f) for f in d.get("fields") or [] if f != "status" or action != "assistant_note_archived"]
        if kind:
            out.append(kind if action != "assistant_note_changed" or not fields else f"{kind} · changed its {', '.join(fields)}")
        if action == "assistant_note_changed" and d.get("status") in ("resolved", "archived") and "status" in (d.get("fields") or []):
            out.append(f"Now {d['status']}")
    if action in SETTING_ACTIONS:
        if d.get("added") or d.get("removed"):
            out += [f"Added: {', '.join(d['added'])}"] if d.get("added") else []
            out += [f"Removed: {', '.join(d['removed'])}"] if d.get("removed") else []
        elif d.get("old") or d.get("new"):
            out.append(f"{d.get('old') or '-'} \u2192 {d.get('new') or '-'}")
    return out


@dataclass(frozen=True)
class Filters:
    kind: str = "all"
    user_id: int | None = None
    date_from: date | None = None  # IST days, both included
    date_to: date | None = None


def _ist_midnight_utc(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=IST).astimezone(timezone.utc)


def _query(session, filters: Filters):
    query = session.query(AuditLog).filter(AuditLog.action.notin_(DATA_ACTIONS))
    actions = KINDS.get(filters.kind)
    if actions:
        query = query.filter(AuditLog.action.in_(actions))
    if filters.kind == "assistant":
        query = query.filter(
            or_(
                AuditLog.details["via"].as_string() == "assistant",
                and_(AuditLog.action.in_(NOTE_ACTIONS), AuditLog.details["by"].as_string() == "assistant"),
            )
        )
    if filters.user_id is not None:
        query = query.filter(AuditLog.user_id == filters.user_id)
    if filters.date_from is not None:
        query = query.filter(AuditLog.created_at >= _ist_midnight_utc(filters.date_from))
    if filters.date_to is not None:
        query = query.filter(AuditLog.created_at < _ist_midnight_utc(filters.date_to + timedelta(days=1)))
    return query


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:  # SQLite gives UTC without saying so
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def page(session, filters: Filters, page_number: int = 1, page_size: int = PAGE_SIZE) -> dict:
    """One page of the log, newest first: {total, page, page_size, items}."""
    query = _query(session, filters)
    total = query.count()
    page_number = max(1, page_number)
    rows = (
        query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset((page_number - 1) * page_size)
        .limit(page_size)
        .all()
    )

    user_ids = {r.user_id for r in rows if r.user_id} | {
        _int(r.entity_id) for r in rows if r.entity_type == "user" and _int(r.entity_id)
    }
    users = {u.id: u for u in session.query(User).filter(User.id.in_(user_ids)).all()} if user_ids else {}
    post_ids = {_int(r.entity_id) for r in rows if r.entity_type == "post" and _int(r.entity_id)}
    posts = {p.id: p for p in session.query(Post).filter(Post.id.in_(post_ids)).all()} if post_ids else {}
    topic_ids = {p.topic_id for p in posts.values() if p.topic_id}
    topics = (
        {t.id: t.topic_name for t in session.query(TopicRow).filter(TopicRow.id.in_(topic_ids)).all()}
        if topic_ids else {}
    )
    video_ids = {_int(r.entity_id) for r in rows if r.entity_type == "video" and _int(r.entity_id)}
    videos = (
        {v.id: v.title for v in session.query(VideoRow).filter(VideoRow.id.in_(video_ids)).all()} if video_ids else {}
    )
    saved = (
        {s.video_id: s.id for s in session.query(SavedVideo).filter(SavedVideo.video_id.in_(video_ids)).all()}
        if video_ids else {}
    )

    def item(row: AuditLog, d: dict) -> dict | None:
        entity = _int(row.entity_id)
        if row.entity_type == "post" and entity:
            post = posts.get(entity)
            title = d.get("title") or (topics.get(post.topic_id) if post and post.topic_id else None)
            if post is None:
                return {"title": f"{title} (deleted)" if title else f"Post {entity} (deleted)", "link": None}
            return {"title": title or f"Post {entity}", "link": f"/content/posts/{entity}"}
        if row.entity_type == "video" and entity:
            # The video stays in the Video Agent's list after its saved copy is deleted; it links while it's saved.
            title = d.get("title") or videos.get(entity) or f"Video {entity}"
            saved_id = saved.get(entity)
            return {"title": title, "link": f"/saved-videos?open={saved_id}" if saved_id else None}
        if row.entity_type == "user" and row.action not in SIGN_IN_ACTIONS and entity:
            person = users.get(entity)
            return {"title": person.name if person else f"Person {entity}", "link": None}
        if d.get("title"):
            return {"title": str(d["title"]), "link": None}
        return None

    items = []
    for row in rows:
        d = row.details if isinstance(row.details, dict) else {}
        who = users.get(row.user_id) if row.user_id else None
        items.append(
            {
                "id": row.id,
                "at": _iso(row.created_at),
                "user": {"id": who.id, "name": who.name, "email": who.email} if who else None,
                "action": row.action,
                "kind": kind_of(row.action),
                "tone": tone_of(row.action),
                "summary": describe(row.action, d),
                "item": item(row, d),
                "post_url": d.get("post_url") if isinstance(d.get("post_url"), str) else None,
                "extra": _extra(row.action, d),
            }
        )
    return {"total": total, "page": page_number, "page_size": page_size, "items": items}
