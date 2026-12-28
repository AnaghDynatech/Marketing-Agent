"""What the Assistant costs and does, for the Admin's Assistant usage page (app/routers/admin.py).

Numbers only: who used it, how many replies and model calls, the tokens (the Assistant's own and the content
pipeline's while it made or edited posts), and which actions it took. Never chat titles, messages, or tool inputs
and outputs: chats stay private to the person who started them, Admin included.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from app.db.models import AgentFile, AgentRun, AgentTraceEvent, User

# Plain names for the tools in the replies list.
TOOL_NAMES = {
    "list_topics": "Looked up topics",
    "read_topic": "Read a topic",
    "search_posts": "Looked up posts",
    "read_post": "Read a post",
    "list_videos": "Looked up videos",
    "read_video": "Read a video",
    "list_assets": "Looked at brand assets",
    "save_note": "Saved a note",
    "update_note": "Changed a note",
    "read_note": "Read a note",
    "check_post": "Checked a post",
    "generate_post": "Made a post",
    "edit_post": "Edited a post",
    "regenerate_version": "Wrote a fresh version",
    "set_hashtags": "Changed hashtags",
    "generate_image": "Made an image",
    "submit_for_review": "Sent a post for review",
    "publish_post": "Posted a post on LinkedIn",
    "schedule_post": "Scheduled a post",
    "remove_post_from_linkedin": "Removed a post from LinkedIn",
    "read_file": "Read a file",
    "run_research": "Ran the Research Agent",
    "show_topics": "Showed the topics",
    "list_selected_topics": "Looked up the selected topics",
    "select_topics": "Changed the selected topics",
    "run_video_agent": "Ran the Video Agent",
    "save_videos": "Saved videos",
    "write_video_caption": "Wrote a video's caption",
    "submit_video_for_review": "Sent a video for approval",
    "post_video": "Posted a video on LinkedIn",
    "schedule_video": "Scheduled a video",
    "remove_video_from_linkedin": "Removed a video from LinkedIn",
    "list_pending_requests": "Looked up pending requests",
}
EDIT_TOOLS = ("edit_post", "regenerate_version", "set_hashtags")
MODEL_CALL_TYPES = ("llm_call", "title", "compaction")  # the Assistant's own model calls
PIPELINE_CALL = "tool_llm"  # the content pipeline's, inside an action
RUNS_PAGE_SIZE = 25


def _since(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)  # SQLite gives naive UTC


def _iso(value: datetime | None) -> str | None:
    value = _aware(value)
    return value.isoformat() if value else None


def _traces(session, run_ids: list[int]) -> list[tuple]:
    if not run_ids:
        return []
    return (
        session.query(
            AgentTraceEvent.run_id, AgentTraceEvent.type, AgentTraceEvent.name, AgentTraceEvent.input_tokens,
            AgentTraceEvent.output_tokens, AgentTraceEvent.data,
        )
        .filter(AgentTraceEvent.run_id.in_(run_ids))
        .all()
    )


def _done(trace_type: str, data: dict | None) -> bool:
    return trace_type == "tool_call" and not (data or {}).get("is_error")


def _images_read(session, days: int) -> list[tuple[int, dict]]:
    """(person, what describing it used) for each image added to a chat in the period (agent/files.py)."""
    rows = (
        session.query(AgentFile.user_id, AgentFile.meta)
        .filter(AgentFile.created_at >= _since(days), AgentFile.kind == "image")
        .all()
    )
    return [(user_id, (meta or {}).get("usage") or {}) for user_id, meta in rows if (meta or {}).get("usage")]


def usage(session, days: int) -> dict[str, Any]:
    """Per person and per model, over the last `days` days (with the images added to chats, each described once by
    the small model: a "files" call)."""
    runs = session.query(AgentRun).filter(AgentRun.started_at >= _since(days)).all()
    by_run = {r.id: r for r in runs}
    traces = _traces(session, list(by_run))
    images = _images_read(session, days)
    user_ids = {r.user_id for r in runs} | {user_id for user_id, _ in images}
    names = {u.id: u for u in session.query(User).filter(User.id.in_(user_ids))} if user_ids else {}

    people: dict[int, dict[str, Any]] = {}
    chats: dict[int, set[int]] = defaultdict(set)

    def person(user_id: int) -> dict[str, Any]:
        return people.setdefault(
            user_id,
            {
                "user_id": user_id, "name": names[user_id].name if user_id in names else f"User {user_id}",
                "role": names[user_id].role if user_id in names else "", "chats": 0, "replies": 0,
                "model_calls": 0, "pipeline_calls": 0, "input_tokens": 0, "output_tokens": 0, "cached_tokens": 0,
                "posts_made": 0, "edits": 0, "submits": 0, "errors": 0, "last_used": None,
            },
        )

    for r in runs:
        p = person(r.user_id)
        chats[r.user_id].add(r.conversation_id)
        p["replies"] += 1
        p["input_tokens"] += r.input_tokens or 0
        p["output_tokens"] += r.output_tokens or 0
        p["cached_tokens"] += r.cached_tokens or 0
        p["errors"] += 1 if r.status == "error" else 0
        started = _aware(r.started_at)
        if started and (p["last_used"] is None or started > p["last_used"]):
            p["last_used"] = started

    models: dict[str, dict[str, Any]] = {}
    for run_id, type_, name, input_tokens, output_tokens, data in traces:
        p = people.get(by_run[run_id].user_id)
        if p is None:
            continue
        if type_ in MODEL_CALL_TYPES:
            p["model_calls"] += 1
        elif type_ == PIPELINE_CALL:
            p["pipeline_calls"] += 1
        if _done(type_, data):
            if name == "generate_post":
                p["posts_made"] += 1
            elif name in EDIT_TOOLS:
                p["edits"] += 1
            elif name == "submit_for_review":
                p["submits"] += 1
        if type_ in (*MODEL_CALL_TYPES, PIPELINE_CALL):
            m = models.setdefault(
                name or "unknown",
                {"model": name or "unknown", "use": set(), "calls": 0, "input_tokens": 0, "output_tokens": 0, "cached_tokens": 0},
            )
            made_by = data or {}
            # The Video Agent's scope check uses the Research Agent's model client, so the tool says whose call it was.
            pipeline_use = ("videos" if made_by.get("tool") in ("run_video_agent", "write_video_caption")
                            else "research" if made_by.get("purpose") == "research" else "posts")
            m["use"].add(pipeline_use if type_ == PIPELINE_CALL else "assistant")
            m["calls"] += 1
            m["input_tokens"] += input_tokens or 0
            m["output_tokens"] += output_tokens or 0
            m["cached_tokens"] += int((data or {}).get("cached_tokens") or 0)

    for user_id, used in images:
        p = person(user_id)
        p["pipeline_calls"] += 1
        for key in ("input_tokens", "output_tokens", "cached_tokens"):
            p[key] += int(used.get(key) or 0)
        model = str(used.get("model") or "unknown")
        m = models.setdefault(
            model, {"model": model, "use": set(), "calls": 0, "input_tokens": 0, "output_tokens": 0, "cached_tokens": 0}
        )
        m["use"].add("files")
        m["calls"] += 1
        for key in ("input_tokens", "output_tokens", "cached_tokens"):
            m[key] += int(used.get(key) or 0)

    for user_id, p in people.items():
        p["chats"] = len(chats[user_id])
        p["last_used"] = _iso(p["last_used"])
    rows = sorted(people.values(), key=lambda p: (-(p["input_tokens"] + p["output_tokens"]), p["name"]))
    totals = {
        key: sum(p[key] for p in rows)
        for key in (
            "chats", "replies", "model_calls", "pipeline_calls", "input_tokens", "output_tokens", "cached_tokens",
            "posts_made", "edits", "submits", "errors",
        )
    }
    totals["people"] = len(rows)
    model_rows = sorted(
        ({**m, "use": sorted(m["use"])} for m in models.values()),
        key=lambda m: -(m["input_tokens"] + m["output_tokens"]),
    )
    return {"days": days, "since": _iso(_since(days)), "totals": totals, "people": rows, "models": model_rows}


def runs(session, days: int, user_id: int | None = None, page: int = 1) -> dict[str, Any]:
    """The replies, newest first: who, when, how long, steps, tokens, the actions taken (as plain names)."""
    query = session.query(AgentRun).filter(AgentRun.started_at >= _since(days))
    if user_id is not None:
        query = query.filter(AgentRun.user_id == user_id)
    total = query.count()
    page = max(1, page)
    rows = (
        query.order_by(AgentRun.started_at.desc(), AgentRun.id.desc())
        .offset((page - 1) * RUNS_PAGE_SIZE)
        .limit(RUNS_PAGE_SIZE)
        .all()
    )
    traces = _traces(session, [r.id for r in rows])
    tools: dict[int, Counter] = defaultdict(Counter)
    failed: dict[int, Counter] = defaultdict(Counter)
    pipeline: Counter = Counter()
    for run_id, type_, name, _i, _o, data in traces:
        if type_ == "tool_call":
            tools[run_id][name] += 1
            if (data or {}).get("is_error"):
                failed[run_id][name] += 1
        elif type_ == PIPELINE_CALL:
            pipeline[run_id] += 1
    names = {u.id: u.name for u in session.query(User).filter(User.id.in_({r.user_id for r in rows}))} if rows else {}
    items = []
    for r in rows:
        started, ended = _aware(r.started_at), _aware(r.ended_at)
        items.append(
            {
                "id": r.id,
                "user_id": r.user_id,
                "name": names.get(r.user_id, f"User {r.user_id}"),
                "started_at": _iso(started),
                "seconds": int((ended - started).total_seconds()) if started and ended else None,
                "status": r.status,
                "steps": r.steps or 0,
                "pipeline_calls": pipeline[r.id],
                "input_tokens": r.input_tokens or 0,
                "output_tokens": r.output_tokens or 0,
                "cached_tokens": r.cached_tokens or 0,
                "tools": [
                    {"name": TOOL_NAMES.get(name, name.replace("_", " ").capitalize()), "count": n, "failed": failed[r.id][name]}
                    for name, n in tools[r.id].most_common()
                ],
                "error": (r.error or "")[:300] or None,
            }
        )
    return {"total": total, "page": page, "page_size": RUNS_PAGE_SIZE, "items": items}
