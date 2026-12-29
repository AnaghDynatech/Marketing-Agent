"""Read-only look-ups (Phase 1): topics, posts, videos and brand assets. Nothing here changes any data.

Results are compact text the model reads; ids are in brackets ([topic 12], [post 45]) so it can look closer.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException

from agent import store
from agent.outcome import ToolOutcome
from agent.tools.registry import STR, ToolContext, obj, register
from app.db.models import Asset, Post, PostPlatform, PostVersion, SavedVideo, Topic, Video, VideoReview, VideoTranscript
from app.video_reviews import current_caption
from app.workflow import AWAITING, DIRECTOR, DRAFTING, IST, MARKETING, POSTED, READY, SCHEDULED
from content_agent import validation

POST_STATUSES = [DRAFTING, AWAITING, MARKETING, DIRECTOR, READY, SCHEDULED, POSTED]
TRANSCRIPT_PART_CHARS = 6000
CARD_CAPTION_CHARS = 220
SCAN_LIMIT = 1000  # newest rows looked through when filtering by words


# ---------------------------------------------------------------------------
# helpers


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)  # SQLite gives naive UTC


def _day(value: datetime | str | None) -> str:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    value = _aware(value)
    return value.astimezone(IST).strftime("%d %b %Y") if value else "no date"


def _when(value: datetime | str | None) -> str:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    value = _aware(value)
    return value.astimezone(IST).strftime("%d %b %Y, %H:%M IST") if value else ""


def _since(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


def _words(query: str | None) -> list[str]:
    return [w for w in (query or "").lower().split() if len(w) >= 2]


def _matches(text: str, words: list[str]) -> bool:
    low = text.lower()
    return all(w in low for w in words)


def _short(text: str | None, limit: int) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


def _found(n: int, what: str) -> str:
    return f"Found {n} {what}{'' if n == 1 else 's'}"


# ---------------------------------------------------------------------------
# topics


@register(
    "list_topics",
    "List topics made by the Research Agent or added by hand, newest first: id, date, name, short brief, score, main "
    "source link, and the post made from it if any. Use it for 'what topics did we have…', 'have we covered X', or to "
    "find a topic's id. `query` keeps topics whose name, brief or caption contain all its words.",
    obj(
        {
            "query": {"type": "string", "description": "Words that must all appear, e.g. 'copilot business central'"},
            "days": {"type": "integer", "minimum": 1, "maximum": 365, "description": "How far back (default 30)"},
            "own_only": {"type": "boolean", "description": "Only topics added by hand"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "description": "Default 20"},
        },
        [],
    ),
    label=lambda a: f"Looking up topics about “{a['query']}”" if a.get("query") else "Looking up recent topics",
)
def t_list_topics(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    days, limit, words = a.get("days") or 30, a.get("limit") or 20, _words(a.get("query"))
    with store.get_session() as s:
        q = s.query(Topic).filter(Topic.created_at >= _since(days))
        if a.get("own_only"):
            q = q.filter(Topic.is_own_topic.is_(True))
        rows = q.order_by(Topic.created_at.desc(), Topic.id.desc()).limit(SCAN_LIMIT).all()
        if words:
            rows = [t for t in rows if _matches(" ".join([t.topic_name, t.short_brief or "", t.caption or ""]), words)]
        total, rows = len(rows), rows[:limit]
        ids = [t.id for t in rows]
        posts = s.query(Post.id, Post.topic_id).filter(Post.topic_id.in_(ids)).all() if ids else []
        post_ids = [p.id for p in posts]
        status = {
            pid: st for pid, st in s.query(PostPlatform.post_id, PostPlatform.status).filter(PostPlatform.post_id.in_(post_ids))
        } if post_ids else {}
        post_of: dict[int, list[str]] = {}
        for p in posts:
            post_of.setdefault(p.topic_id, []).append(f"post {p.id} ({status.get(p.id, 'no status')})")
        lines = []
        for t in rows:
            kind = f"added by hand{f' by {t.author_name}' if t.author_name else ''}" if t.is_own_topic else f"research topic, score {t.score}"
            made = f" · {', '.join(post_of[t.id])}" if t.id in post_of else " · no post yet"
            lines.append(
                f"- [topic {t.id}] {_day(t.created_at)} · {t.topic_name} — {_short(t.short_brief, 220)} · {kind}"
                f" · source: {t.source_link or 'none'}{made}"
            )
    scope = f" matching “{a['query']}”" if words else ""
    if not lines:
        return ToolOutcome.text(
            f"No topics{scope} in the last {days} days. Try fewer or other words, or a longer period.",
            summary="No topics found",
        )
    more = f" (showing the newest {len(lines)})" if total > len(lines) else ""
    return ToolOutcome.text(
        f"{total} topic(s){scope} in the last {days} days, newest first{more}:\n" + "\n".join(lines),
        summary=_found(total, "topic"),
    )


@register(
    "read_topic",
    "Read one topic in full: its caption and brief, every source article it was built from (title, link, date, the "
    "lines the Research Agent quoted), and the posts made from it.",
    obj({"topic_id": {"type": "integer"}}, ["topic_id"]),
    label=lambda a: f"Reading topic {a.get('topic_id', '')}",
)
def t_read_topic(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    from app.routers.topics import topic_sources  # the same sources the Topics page shows

    with store.get_session() as s:
        t = s.get(Topic, a["topic_id"])
        if t is None:
            return ToolOutcome.error(f"There is no topic {a['topic_id']}. Use list_topics to find its id.")
        sources, citations = topic_sources(s, t)
        out = [
            f"Topic {t.id}: {t.topic_name}",
            f"Made: {_day(t.created_at)} · {'added by hand' if t.is_own_topic else f'research topic, score {t.score}'}",
            f"Caption: {t.caption}",
            f"Short brief: {t.short_brief}",
            "",
            "Sources:" if sources else "Sources: none recorded",
        ]
        for i, src in enumerate(sources, 1):
            url = src.get("url")
            quotes = [x.get("quote", "") for c in citations for x in c.get("support") or [] if x.get("url") == url][:3]
            main = " (main source)" if src.get("is_primary") else ""
            out.append(
                f"{i}. {src.get('title') or 'Untitled'}{main} · {src.get('source') or ''} · {src.get('published') or 'no date'}"
                f" · {url or 'no link'}"
            )
            out.extend(f"   quoted: “{_short(q, 300)}”" for q in quotes if q)
        posts = s.query(Post).filter(Post.topic_id == t.id).order_by(Post.id).all()
        if posts:
            status = dict(
                s.query(PostPlatform.post_id, PostPlatform.status).filter(PostPlatform.post_id.in_([p.id for p in posts]))
            )
            out.append("")
            out.append("Posts made from it: " + ", ".join(f"post {p.id} ({status.get(p.id, 'no status')})" for p in posts))
        else:
            out.append("\nNo post has been made from this topic yet.")
        name = t.topic_name
    return ToolOutcome.text("\n".join(out), summary=f"Read topic: {_short(name, 60)}")


# ---------------------------------------------------------------------------
# posts


@register(
    "search_posts",
    "Find LinkedIn posts made by the Content Agent, newest first: id, date, topic, review status and the start of the "
    "caption. `query` keeps posts whose topic or captions contain all its words; `status` filters by where the post "
    "is. Use it for 'have we posted about X', 'what did we post last week', 'show the approved posts'. With `show` the "
    "person sees the posts in a card, each with a preview. For what is waiting for approval use list_pending_requests, "
    "unless they ask for everyone's posts at a status.",
    obj(
        {
            "show": {
                "type": "boolean",
                "description": "true when the person wants to see the posts or choose one; false when you only look "
                               "something up for yourself",
            },
            "query": {"type": "string"},
            "status": {"type": "string", "enum": POST_STATUSES},
            "days": {"type": "integer", "minimum": 1, "maximum": 365, "description": "How far back (default 90)"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "description": "Default 20"},
        },
        ["show"],
    ),
    label=lambda a: f"Searching posts for “{a['query']}”" if a.get("query") else "Looking up posts",
)
def t_search_posts(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    days, limit, want = a.get("days") or 90, a.get("limit") or 20, a.get("status")
    found = find_posts(_words(a.get("query")), (want,) if want else (), days)
    scope = (f" matching “{a['query']}”" if _words(a.get("query")) else "") + (f" with status {want}" if want else "")
    if not found:
        return ToolOutcome.text(f"No posts{scope} in the last {days} days.", summary="No posts found")
    more = f" (showing the newest {limit})" if len(found) > limit else ""
    text = (f"{len(found)} post(s){scope} in the last {days} days, newest first{more}:\n"
            + "\n".join(f.line for f in found[:limit]))
    if a["show"]:
        text += "\n\n" + SEEN_IN_CARD
    return ToolOutcome.text(
        text, summary=_found(len(found), "post"), cards=[posts_card("found", found, limit)] if a["show"] else [],
    )


SEEN_IN_CARD = (
    "The person sees these posts in a card: clicking one opens its preview, where an approved one can also be posted or "
    "scheduled and a posted one deleted from LinkedIn. So don't list them again, and never ask for a post's id: one short "
    "sentence is enough."
)


@dataclass(frozen=True)
class FoundPost:
    line: str  # as the model reads it
    item: dict[str, Any]  # its row in the posts card


def posts_card(purpose: str, found: list[FoundPost], limit: int = 20) -> dict[str, Any]:
    """The posts to look at, or to pick one from. purpose: found | publish | schedule | remove."""
    return {"kind": "post_list", "purpose": purpose, "total": len(found), "posts": [f.item for f in found[:limit]]}


def _iso(value: datetime | None) -> str | None:
    return _aware(value).isoformat() if value else None


def find_posts(words: list[str], statuses: tuple[str, ...], days: int | None = None) -> list[FoundPost]:
    """The posts whose topic or captions contain all the words, at one of the statuses (any when empty), newest first."""
    with store.get_session() as s:
        query = s.query(Post).order_by(Post.created_at.desc(), Post.id.desc())
        if days:
            query = query.filter(Post.created_at >= _since(days))
        posts = query.limit(SCAN_LIMIT).all()
        ids = [p.id for p in posts]
        topic_ids = {p.topic_id for p in posts if p.topic_id}
        topics = {t.id: t.topic_name for t in s.query(Topic).filter(Topic.id.in_(topic_ids))} if topic_ids else {}
        versions: dict[int, list[PostVersion]] = {}
        if ids:
            for v in s.query(PostVersion).filter(PostVersion.post_id.in_(ids)).order_by(PostVersion.version_number):
                versions.setdefault(v.post_id, []).append(v)
        platforms: dict[int, list[PostPlatform]] = {}
        if ids:
            for row in s.query(PostPlatform).filter(PostPlatform.post_id.in_(ids)).order_by(PostPlatform.id):
                platforms.setdefault(row.post_id, []).append(row)
        found = []
        for p in posts:
            rows = platforms.get(p.id, [])
            states = [r.status for r in rows] or [p.status]
            if statuses and not set(statuses) & set(states):
                continue
            vs = versions.get(p.id, [])
            if words:
                text = " ".join([topics.get(p.topic_id, "")] + [f"{v.caption or ''} {v.post_description or ''}" for v in vs])
                if not _matches(text, words):
                    continue
            lead = next((v for v in vs if v.is_approved), None) or next((v for v in vs if v.is_chosen), None) or (vs[0] if vs else None)
            caption = f" · v{lead.version_number}: “{_short(lead.caption, 160)}”" if lead and lead.caption else ""
            topic = f"topic “{topics[p.topic_id]}” (topic {p.topic_id})" if p.topic_id in topics else "no topic"
            row = rows[0] if rows else None
            found.append(FoundPost(
                f"- [post {p.id}] {_day(p.created_at)} · {topic} · LinkedIn: {', '.join(states)} · {len(vs)} version(s){caption}",
                {
                    "post_id": p.id, "title": topics.get(p.topic_id) or f"Post {p.id}", "status": states[0],
                    "version_number": lead.version_number if lead else None,
                    "caption": _short(lead.caption, CARD_CAPTION_CHARS) if lead else "",
                    "scheduled_for": _iso(row.scheduled_for) if row else None,
                    "posted_at": _iso(row.posted_at) if row else None,
                    "post_url": row.post_url if row else None,
                },
            ))
    return found


def _graphic_lines(g: dict[str, Any]) -> list[str]:
    out = []
    for key in ("headline", "subheadline", "intro"):
        if g.get(key):
            out.append(f"  {key}: {g[key]}")
    for sec in g.get("sections") or []:
        out.append(f"  section “{sec.get('title', '')}”: {sec.get('body') or ''}")
        out.extend(f"    - {b}" for b in sec.get("bullets") or [])
    for box in g.get("boxes") or []:
        out.append(f"  box “{box.get('title', '')}”: {box.get('detail', '')}")
    for slide in g.get("slides") or []:
        out.append(f"  slide “{slide.get('title', '')}”: {slide.get('body', '')}")
    out.extend(f"  detail: {d}" for d in g.get("details") or [])
    for key in ("bottom_line", "cta_line"):
        if g.get(key):
            out.append(f"  {key}: {g[key]}")
    return out


@register(
    "read_post",
    "Read one post in full: every version's caption, hashtags, layout and the text on its image, which version is "
    "chosen or approved, review history with reviewers' comments, warnings from the checks, and whether it is "
    "scheduled or on LinkedIn.",
    obj({"post_id": {"type": "integer"}}, ["post_id"]),
    label=lambda a: f"Reading post {a.get('post_id', '')}",
)
def t_read_post(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    from app.routers import content  # the same view of a post the Content page shows

    try:
        post = content.get_post(a["post_id"])
    except HTTPException as e:
        if e.status_code == 404:
            return ToolOutcome.error(f"There is no post {a['post_id']}. Use search_posts to find its id.")
        raise
    topic = f"topic “{post['topic_name']}” (topic {post['topic_id']})" if post.get("topic_id") else "no topic"
    out = [f"Post {post['id']} · {topic} · made {_day(post.get('created_at'))}"]
    for pf in post.get("platforms", []):
        out.append(f"\n## {pf['platform']}: {pf['status']}")
        if pf.get("approved_version"):
            out.append(f"Approved version: {pf['approved_version']}")
        if pf.get("scheduled_for"):
            out.append(f"Scheduled for {_when(pf['scheduled_for'])} by {pf.get('scheduled_by') or 'someone'}")
        if pf.get("posted_at"):
            out.append(f"Posted {_when(pf['posted_at'])} by {pf.get('posted_by') or 'someone'} · {pf.get('post_url') or ''}")
        for r in pf.get("reviews", []):
            comment = f" — “{_short(r['comment'], 300)}”" if r.get("comment") else ""
            who = f" by {r['reviewed_by']}" if r.get("reviewed_by") else ""
            out.append(f"Review: v{r['version_number']} {r['stage']} {r['status']}{who} {_day(r.get('reviewed_at') or r.get('requested_at'))}{comment}")
        for v in pf.get("versions", []):
            flags = [f for f, on in (("chosen", v.get("is_chosen")), ("approved", v.get("is_approved"))) if on]
            out.append(f"\n### Version {v['version_number']} · {v.get('status')}{' · ' + ', '.join(flags) if flags else ''}")
            if v.get("layout"):
                out.append(f"Layout: {v['layout']}")
            if v.get("angle"):  # the content angle its page was written in (content_agent/page_angles.py)
                out.append(f"Page angle: {v['angle']}")
            out.append(validation.numbered_caption(v.get("caption") or "", 3000))
            if v.get("hashtags"):
                out.append("Hashtags: " + " ".join(v["hashtags"]))
            g = _graphic_lines(v.get("graphic") or {})
            if g:
                out.append("Text on the image:")
                out.extend(g)
            if v.get("missing_info"):
                out.append("Missing from the sources: " + "; ".join(map(str, v["missing_info"])))
            if v.get("validation_warnings"):
                out.append("Check warnings: " + "; ".join(map(str, v["validation_warnings"]))[:800])
            if v.get("unsupported_snippets"):
                out.append("Lines not found in the sources: " + "; ".join(map(str, v["unsupported_snippets"]))[:600])
            if v.get("changes_requested"):
                cr = v["changes_requested"]
                out.append(f"Sent back at {cr.get('stage')} review by {cr.get('reviewed_by')}: “{cr.get('comment') or ''}”")
            out.append("Image: made" if v.get("image_url") else "Image: not made yet")
    return ToolOutcome.text("\n".join(out), summary=f"Read post {post['id']}")


# ---------------------------------------------------------------------------
# videos


def _video_state(sv: SavedVideo | None, review: VideoReview | None) -> str:
    if sv is None:
        return "kept by the Video Agent, not saved"
    if sv.status == "saving":
        return "saving (downloading)"
    if sv.status == "failed":
        return f"save failed ({_short(sv.error, 120)})"
    if sv.posted_at:
        return f"posted on LinkedIn {_day(sv.posted_at)} · {sv.post_url or ''}"
    if sv.scheduled_for:
        return f"scheduled for {_when(sv.scheduled_for)}"
    if review is None:
        return "saved, caption not sent for review yet"
    if review.status == "pending":
        return f"saved, caption waiting for {review.stage} review"
    if review.status == "rejected":
        return f"saved, caption sent back at {review.stage} review: “{_short(review.review_note, 200)}”"
    if review.stage == "director":
        return "saved, caption approved, ready to post"
    return "saved, caption approved by Marketing"


def _video_rows(s, video_ids: list[int]) -> tuple[dict[int, SavedVideo], dict[int, VideoReview]]:
    saved = {sv.video_id: sv for sv in s.query(SavedVideo).filter(SavedVideo.video_id.in_(video_ids))} if video_ids else {}
    reviews: dict[int, VideoReview] = {}
    if saved:
        for r in s.query(VideoReview).filter(VideoReview.saved_video_id.in_([sv.id for sv in saved.values()])).order_by(VideoReview.id):
            reviews[r.saved_video_id] = r  # the newest wins
    return saved, {vid: reviews[sv.id] for vid, sv in saved.items() if sv.id in reviews}


def _duration(seconds: int | None) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}" if seconds else "?"


@register(
    "list_videos",
    "List YouTube videos kept by the Video Agent, newest upload first: id, upload date, title, channel, length, and "
    "where it is (saved, caption in review, approved, scheduled, posted). `query` keeps videos whose title or "
    "description contain all its words.",
    obj(
        {
            "show": {
                "type": "boolean",
                "description": "true when the person wants to see the videos or choose one; false when you only look "
                               "something up for yourself",
            },
            "query": STR,
            "days": {"type": "integer", "minimum": 1, "maximum": 365, "description": "Uploaded in the last N days (default 60)"},
            "saved_only": {"type": "boolean", "description": "Only videos saved for posting"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "description": "Default 20"},
        },
        ["show"],
    ),
    label=lambda a: f"Looking up videos about “{a['query']}”" if a.get("query") else "Looking up videos",
)
def t_list_videos(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    from agent.tools.videos import videos_card
    from video_agent.agent import video_item

    days, limit, words = a.get("days") or 60, a.get("limit") or 20, _words(a.get("query"))
    since = _since(days)
    with store.get_session() as s:
        rows = s.query(Video).order_by(Video.id.desc()).limit(SCAN_LIMIT).all()
        saved, reviews = _video_rows(s, [v.id for v in rows])
        picked = []
        for v in rows:
            published = _aware(v.published_at)
            if published is not None and published < since and v.id not in saved:
                continue
            if a.get("saved_only") and v.id not in saved:
                continue
            if words and not _matches(f"{v.title} {v.description or ''}", words):
                continue
            picked.append(v)
        picked.sort(key=lambda v: _aware(v.published_at) or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
        lines = [
            f"- [video {v.id}] uploaded {_day(v.published_at)} · {v.title} · {v.channel} · {_duration(v.duration_seconds)}"
            f" · {_video_state(saved.get(v.id), reviews.get(v.id))}"
            for v in picked[:limit]
        ]
        items = [video_item(v) for v in picked[:limit]] if a["show"] else []
    scope = f" matching “{a['query']}”" if words else ""
    if not lines:
        return ToolOutcome.text(f"No videos{scope} uploaded in the last {days} days.", summary="No videos found")
    more = f" (showing {limit})" if len(picked) > limit else ""
    text = f"{len(picked)} video(s){scope}{more}:\n" + "\n".join(lines)
    if not items:
        return ToolOutcome.text(text, summary=_found(len(picked), "video"))
    notes = [f"Showing the newest {limit} of {len(picked)}."] if len(picked) > limit else []
    all_saved = all(v["id"] in saved for v in items)
    return ToolOutcome.text(
        text + "\n\n" + VIDEOS_IN_CARD,
        summary=_found(len(picked), "video"),
        cards=[{**videos_card("listed", items, notes=notes), "total": len(picked), "all_saved": all_saved}],
    )


VIDEOS_IN_CARD = (
    "The person sees these videos in a card: each saved one has a Preview button, which opens it in a popup with its "
    "caption, and buttons to post or schedule it once it is approved. So don't list them again, and never ask for a "
    "video's id: one short sentence is enough."
)


@register(
    "read_video",
    "Read one kept video: title, channel, YouTube description, where it is, its LinkedIn caption if one was written, "
    f"and its transcript (what is said in it) in parts of {TRANSCRIPT_PART_CHARS} characters; pass `offset` to "
    "read on.",
    obj({"video_id": {"type": "integer"}, "offset": {"type": "integer", "minimum": 0}}, ["video_id"]),
    label=lambda a: f"Reading video {a.get('video_id', '')}",
)
def t_read_video(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    offset = a.get("offset") or 0
    with store.get_session() as s:
        v = s.get(Video, a["video_id"])
        if v is None:
            return ToolOutcome.error(f"There is no video {a['video_id']}. Use list_videos to find its id.")
        saved, reviews = _video_rows(s, [v.id])
        transcript = s.query(VideoTranscript).filter_by(video_url=v.url).one_or_none()
        out = [
            f"Video {v.id}: {v.title}",
            f"Channel: {v.channel} · uploaded {_day(v.published_at)} · {_duration(v.duration_seconds)} · {v.url}",
            f"Where it is: {_video_state(saved.get(v.id), reviews.get(v.id))}",
            f"YouTube description: {_short(v.description, 1500) or '(none)'}",
        ]
        if v.id in saved:
            caption = current_caption(s, saved[v.id], reviews.get(v.id), {})
            out.append(f"LinkedIn caption now:\n{caption['text']}" if caption else "LinkedIn caption: not written yet.")
            if caption and caption["not_in_video"]:
                out.append("In this caption but not from the video: "
                           + " ".join(f"“{m['text']}” ({m['why']})" for m in caption["not_in_video"]))
        if transcript is None or not transcript.has_transcript or not transcript.transcript_text:
            out.append("Transcript: not available.")
        else:
            text = transcript.transcript_text
            part = text[offset : offset + TRANSCRIPT_PART_CHARS]
            end = offset + len(part)
            more = f" Continue with offset={end}." if end < len(text) else " (end)"
            out.append(f"Transcript, characters {offset}-{end} of {len(text)}:{more}\n{part}")
        title = v.title
    return ToolOutcome.text("\n".join(out), summary=f"Read video: {_short(title, 60)}")


# ---------------------------------------------------------------------------
# brand assets


@register(
    "list_assets",
    "List the brand assets uploaded on the Assets page (logos, badges, icons, fonts…): name, kind and the description "
    "of when to use it. You never see the files themselves.",
    obj({}, []),
    label=lambda a: "Looking at the brand assets",
)
def t_list_assets(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    with store.get_session() as s:
        rows = s.query(Asset).order_by(Asset.id.desc()).limit(200).all()
        lines = [f"- [asset {x.id}] {x.name} ({x.asset_type}), uploaded {_day(x.created_at)}: {_short(x.description, 300)}" for x in rows]
    if not lines:
        return ToolOutcome.text("No brand assets have been uploaded.", summary="No assets")
    return ToolOutcome.text(f"{len(lines)} brand asset(s), newest first:\n" + "\n".join(lines), summary=_found(len(lines), "asset"))
