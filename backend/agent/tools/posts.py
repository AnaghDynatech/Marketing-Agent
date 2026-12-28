"""Post actions (Phase 2): the Assistant makes, edits, checks and submits LinkedIn posts, and makes their images, the
way the Content page does.

Each tool calls the Content page's own functions (app/routers/content.py) as the person whose chat this is
(agent/acting.py), so the same rules, records and notifications apply. Making a post, writing a fresh version of one
and submitting one wait for the person's go-ahead (the "Go ahead?" card, agent/loop.py). A change either goes into the version itself or is saved as a
new version (save_as), as the person chooses once per chat (agent/context.py edit_choice; the first time, the
Assistant asks them); a change can be to one paragraph only (edit_post's paragraph). Files from the chat (agent/files.py) can be extra sources of a post: they stay its sources, and
a post can be made from files alone (a topic added by hand from them). A version's image is made at once when the
person asks for it (the "/" menu, the Post tab's button, or their own words); replacing an image asks first.
A post the Director approved can be posted on LinkedIn or scheduled from the chat, and a posted one deleted from
LinkedIn (Marketing Head, Director, Admin), always after the person's go-ahead; without a post named, they get a card of
the posts to pick from. Approving and deleting a post in the app are not tools: people do them on their pages.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import HTTPException

from agent import files as chat_files
from agent import store
from agent.acting import current_user
from agent.outcome import ToolOutcome
from agent.tools import read
from agent.tools.posting import TIME_IST, account, asked_time, at_that_time, ist
from agent.tools.registry import STR, ConfirmPreview, ToolContext, obj, register
from app import linkedin, linkedin_posting
from app.content_rules import default_versions_per_post, find_angle, load_rules
from app.db.models import (
    AgentFile, AgentMessage, Platform, Post, PostPlatform, PostVersion, SelectedContent, Topic,
)
from app.storage import resolve_generated_image_path
from app.workflow import (
    ATTEMPT_SENDING, ATTEMPT_UNKNOWN, AWAITING, DRAFTING, LINKEDIN_REMOVE_ROLES, POSTABLE_STATUSES, POSTED, attempt_state,
)
from content_agent import citations as cites
from content_agent import post_check, progress, validation
from content_agent.edit_client import is_length_problem
from content_agent.llm_client import word_count as _words
from content_agent.config import MAX_VERSIONS_PER_POST, MIN_VERSIONS_PER_POST
from content_agent.config import load_config as content_config

PLATFORM = "LinkedIn"
EDITABLE = (DRAFTING, AWAITING)  # not yet submitted; later a reviewer has to send the post back first
CAPTION_SHOWN = 1500
WARNINGS_ON_CARD = 5
NO_IMAGE_HINT = "You can ask for it here first."
IMAGE_AFTERWARDS = "The image is made afterwards: ask for it here when the text is right."

SAVE_AS = {
    "type": "string", "enum": ["current", "new"],
    "description": "current: change this version itself, no new version. new: save the change as a new version and "
                   "keep this one as it was. Use the way the person chose for this chat.",
}
REMEMBER = {
    "type": "boolean",
    "description": "Leave it out. false only with save_as \"new\" when the version can't be changed itself and "
                   "the person agreed to a new version instead: the chat keeps the way they chose before.",
}
FILES = {
    "type": "array",
    "maxItems": cites.MAX_FILE_SOURCES,
    "description": "Files from this chat to use as sources too, when the person wants them used (at most "
                   f"{cites.MAX_FILE_SOURCES}). They stay the post's sources for later changes.",
    "items": obj(
        {
            "file_id": {"type": "integer"},
            "parts": {
                "type": "array", "items": {"type": "integer", "minimum": 1},
                "description": "The parts that matter, for a long file (leave it out to use it from the start)",
            },
        },
        ["file_id"],
    ),
}
NEW_TOPIC = {
    **obj(
        {
            "title": {"type": "string", "description": "A short, specific topic name"},
            "caption": {"type": "string", "description": "2 or 3 sentences on what the files say, from the files only"},
            "brief": {"type": "string", "description": "Why it matters to the readers, from the files only"},
            "industry": {"type": "string", "description": "Leave it out for IT"},
        },
        ["title", "caption", "brief"],
    ),
    "description": "Instead of topic_id, for a post made from files only: the topic to add by hand (the Topics page "
                   "shows it as added by the person), from what the files say. Needs files.",
}
DEFAULT_INDUSTRY = "IT"
NEW_TOPIC_LIMITS = {"title": 200, "caption": 1_500, "brief": 3_000}


def _content():
    """The Content page's functions (imported when used: the router module is large)."""
    from app.routers import content

    return content


def _http(e: HTTPException) -> ToolOutcome:
    detail = e.detail if isinstance(e.detail, str) else str(e.detail)
    return ToolOutcome.error(detail)


def _short(text: Any, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _view(post_id: int) -> dict[str, Any] | ToolOutcome:
    """The post as the Content page shows it, or an error the model can act on."""
    try:
        return _content().get_post(post_id)
    except HTTPException as e:
        if e.status_code == 404:
            return ToolOutcome.error(f"There is no post {post_id}. Use search_posts to find its id.")
        raise


def _linkedin(view: dict[str, Any]) -> dict[str, Any] | None:
    return next((pf for pf in view.get("platforms", []) if pf.get("platform") == PLATFORM), None)


def _version(pf: dict[str, Any], number: int) -> dict[str, Any] | None:
    return next((v for v in pf.get("versions", []) if v.get("version_number") == number), None)


def _newest(pf: dict[str, Any]) -> dict[str, Any] | None:
    versions = pf.get("versions") or []
    return max(versions, key=lambda v: v["version_number"]) if versions else None


def _title(view: dict[str, Any]) -> str:
    return view.get("topic_name") or f"Post {view['id']}"


def _card(view: dict[str, Any], pf: dict[str, Any], version_number: int | None, action: str) -> dict[str, Any]:
    """A post card in the chat: what was made or changed, where the post is now, and the way to open it."""
    return {
        "kind": "post", "action": action, "post_id": view["id"], "title": _title(view), "status": pf.get("status", ""),
        "version_number": version_number, "versions": len(pf.get("versions") or []),
    }


def _version_text(v: dict[str, Any], why: str | None = None) -> str:
    lines = [f"Version {v['version_number']} ({v.get('status', '')}):", validation.numbered_caption(v.get("caption") or "", CAPTION_SHOWN)]
    if v.get("hashtags"):
        lines.append("Hashtags: " + " ".join(v["hashtags"]))
    headline = (v.get("graphic") or {}).get("headline")
    if headline:
        lines.append(f"Headline on the image: {headline}")
    if v.get("angle"):  # the content angle its page was written in (content_agent/page_angles.py)
        lines.append(f"Page angle: {v['angle']}" + (f" (why: {why})" if why else ""))
    warnings = v.get("validation_warnings") or []
    if warnings:
        lines.append(f"{len(warnings)} warning(s) from the writer's checks; run check_post for the full list.")
    return "\n".join(lines)


def _editable(post_id: int) -> tuple[dict[str, Any], dict[str, Any]] | ToolOutcome:
    view = _view(post_id)
    if isinstance(view, ToolOutcome):
        return view
    pf = _linkedin(view)
    if pf is None:
        return ToolOutcome.error(f"Post {post_id} has no {PLATFORM} version.")
    if pf.get("status") not in EDITABLE:
        return ToolOutcome.error(
            f"Post {post_id} is in {pf.get('status')}: it can be changed only before it is submitted for review, or "
            "after a reviewer sends it back. Tell the person; changes after that happen on the Content page."
        )
    return view, pf


def _paragraph_now(before: dict[str, Any] | None, after: dict[str, Any] | None, number: int) -> str:
    """The new text of paragraph `number` after a change to it alone (it may have become two blocks)."""
    now = validation.paragraphs((after or {}).get("caption") or "")
    was = validation.paragraphs((before or {}).get("caption") or "")
    return " ".join(now[number - 1: number + max(0, len(now) - len(was))])


def _locked(e: HTTPException, a: dict[str, Any]) -> ToolOutcome:
    """A change in the version itself that the Content page refused (409: chosen, in review or approved)."""
    detail = e.detail if isinstance(e.detail, str) else str(e.detail)
    return ToolOutcome.error(
        f"Version {a['version_number']} of post {a['post_id']} can't be changed itself: {detail} Tell the person and "
        "ask whether to save the change as a new version instead (then use save_as \"new\" with remember false). Don't "
        "make a new version without asking."
    )


def caption_change(
    before: dict[str, Any] | None, after: dict[str, Any] | None, paragraph: int | None = None
) -> dict[str, Any] | None:
    """What an edit changed, for its card's before and after: the caption paragraph by paragraph (a run of unchanged
    ones is only counted), and the hashtags when they changed. None when there is nothing to compare or no change."""
    if not before or not after:
        return None
    was = validation.paragraphs(before.get("caption") or "")
    now = validation.paragraphs(after.get("caption") or "")
    parts: list[dict[str, Any]] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=was, b=now, autojunk=False).get_opcodes():
        if op == "equal":
            parts.append({"kind": "same", "count": i2 - i1})
            continue
        parts += [{"kind": "removed", "text": text} for text in was[i1:i2]]
        parts += [{"kind": "added", "text": text} for text in now[j1:j2]]
    change: dict[str, Any] = {"paragraph": paragraph, "parts": parts}
    tags_was, tags_now = list(before.get("hashtags") or []), list(after.get("hashtags") or [])
    if tags_was != tags_now:
        change["hashtags"] = {"before": tags_was, "after": tags_now}
    if "hashtags" not in change and all(p["kind"] == "same" for p in parts):
        return None
    return change


def _with_change(card: dict[str, Any], change: dict[str, Any] | None) -> dict[str, Any]:
    return {**card, "change": change} if change else card


def _edited(
    view: dict[str, Any], pf: dict[str, Any], number: int, what: str, before: dict[str, Any] | None = None,
    paragraph: int | None = None,
) -> ToolOutcome:
    """The result of a change made in the version itself; `before`: the version as it was, for the card's before and
    after."""
    v = _version(pf, number)
    if v is None:
        return ToolOutcome.error("The edit returned no version.")
    return ToolOutcome.text(
        f"{what} Version {number} of post {view['id']} was changed itself; no new version was made (the post has "
        f"{len(pf.get('versions') or [])}). Open: /content/posts/{view['id']}\n\n"
        + _version_text(v)
        + "\n\nRun check_post on it before you tell the person it is ready.",
        summary=f"Changed version {number} of post {view['id']}",
        cards=[_with_change(_card(view, pf, number, "edited"), caption_change(before, v, paragraph))],
    )


def _changed(
    view: dict[str, Any], pf: dict[str, Any], what: str, before: dict[str, Any] | None = None,
    paragraph: int | None = None,
) -> ToolOutcome:
    """The result of an edit that made a new version (the newest); `before`: the version it was made from, for the
    card's before and after."""
    new = _newest(pf)
    if new is None:
        return ToolOutcome.error("The edit returned no version.")
    return ToolOutcome.text(
        f"{what} Post {view['id']} now has {len(pf['versions'])} versions; the new one is version "
        f"{new['version_number']} (the older ones stay as they were). Open: /content/posts/{view['id']}\n\n"
        + _version_text(new)
        + "\n\nRun check_post on it before you tell the person it is ready.",
        summary=f"Made version {new['version_number']} of post {view['id']}",
        cards=[_with_change(_card(view, pf, new["version_number"], "changed"), caption_change(before, new, paragraph))],
    )


# ---------------------------------------------------------------------------
# checking a version (also used by the submit card)


def _check(post_id: int, version_number: int | None) -> tuple[int, post_check.Findings] | ToolOutcome:
    """(version checked, findings) for the post's LinkedIn version: the one asked for, else the chosen, else newest."""
    with store.get_session() as s:
        post = s.get(Post, post_id)
        if post is None:
            return ToolOutcome.error(f"There is no post {post_id}. Use search_posts to find its id.")
        platform = s.query(Platform).filter_by(name=PLATFORM).one_or_none()
        versions = (
            s.query(PostVersion)
            .filter(PostVersion.post_id == post_id, PostVersion.platform_id == (platform.id if platform else -1))
            .order_by(PostVersion.version_number)
            .all()
        )
        if not versions:
            return ToolOutcome.error(f"Post {post_id} has no {PLATFORM} versions.")
        if version_number is not None:
            v = next((x for x in versions if x.version_number == version_number), None)
            if v is None:
                numbers = ", ".join(str(x.version_number) for x in versions)
                return ToolOutcome.error(f"Post {post_id} has no version {version_number} (it has {numbers}).")
        else:
            v = next((x for x in versions if x.is_chosen), None) or versions[-1]
        topic = s.get(Topic, post.topic_id) if post.topic_id else None
        cited = _content()._citation_records(s, [v.id]).get(v.id) or {}
        found = post_check.findings(
            caption=v.caption or "", hashtags=v.hashtags, graphic=v.graphic, layout=v.layout,
            missing_info=v.missing_info, topic_name=topic.topic_name if topic else "",
            grounding_warning=bool(v.grounding_warning),
            unsupported_snippets=v.unsupported_snippets, source_status=v.source_status,
            citations=list(cited.get("citations") or []), has_image=bool(v.image_link), rules=load_rules(s),
        )
        return v.version_number, found


CHECK_GROUPS = (
    ("caption", "Caption and hashtags (edit_post fixes these; set_hashtags replaces the hashtags)"),
    ("image_text", "Text on the image (edit_post leaves it as it is; only regenerate_version writes new image text, "
                   "with a new caption too, so tell the person rather than editing for these)"),
    ("sources", "Sources (compare with the topic's sources in read_topic; edit_post can drop or soften a caption line "
                "that no source backs)"),
)


# The Assistant's own rounds of check and fix of one version in one reply (system.md says so; enforced here since
# 24 Dec 2026, when a live test saw seven). Edits before the first check, which the person asked for, don't count.
FIX_ROUNDS = 2


def _rounds_done(ctx: ToolContext, post_id: int, version_number: int) -> ToolOutcome | None:
    """The answer to a change of a version checked more than FIX_ROUNDS times in this reply; None while it may change."""
    if ctx.checks.get((post_id, version_number), 0) <= FIX_ROUNDS:
        return None
    return ToolOutcome.text(
        f"Not changed: you have checked version {version_number} of post {post_id} {FIX_ROUNDS + 1} times in this "
        "reply, with your own fixes in between, so don't change it again in this reply. Tell the person what "
        "check_post still reports and offer to fix it; their next message can ask for more changes.",
        summary="Left as it is",
    )


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {p}" for p in items)


@register(
    "check_post",
    "Check one version of a post against the Content Agent's rules: the caption (length, structure, hook, closing, "
    "plain language), the hashtags, the text on the image, lines not confirmed by a source, and whether it has an "
    "image. Without version_number it checks the chosen version, else the newest. The result groups what it finds by "
    "what can fix it.",
    obj({"post_id": {"type": "integer"}, "version_number": {"type": "integer"}}, ["post_id"]),
    label=lambda a: f"Checking post {a['post_id']}" if a.get("post_id") else "Checking the post",
)
def t_check_post(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    checked = _check(a["post_id"], a.get("version_number"))
    if isinstance(checked, ToolOutcome):
        return checked
    number, found = checked
    rounds = ctx.checks[(a["post_id"], number)] = ctx.checks.get((a["post_id"], number), 0) + 1
    where = f"Post {a['post_id']}, version {number}"
    notebook = "The checks can't see the notebook's rules: compare the draft with them yourself."
    fixes = (
        f"If you just made or changed version {number}, fix what you can in version {number} itself (save_as "
        "\"current\") without asking, whatever this chat's way of saving changes: your own fixes never make a new "
        "version. After a change to one paragraph, fix only that paragraph (the same paragraph number) and tell the "
        "person about the rest. Never change back what the person asked for to meet a rule (a caption they made "
        "shorter or longer stays so): tell them instead. If they only asked for a check, tell them what you found and "
        "offer to fix it."
    )
    if rounds > FIX_ROUNDS:
        fixes = (
            f"Don't change version {number} again in this reply: you have checked it {rounds} times, with your own "
            "fixes in between. Tell the person what is still open and offer to fix it."
        )
    count = len(found.lines())
    if not count:
        return ToolOutcome.text(f"{where}: the checks found nothing to fix. {notebook}", summary="No problems found")
    parts = [f"{where}: {count} thing(s) to fix or check."]
    for group, heading in CHECK_GROUPS:
        items = getattr(found, group)
        if items:
            parts.append(f"{heading}:\n{_bullets(items)}")
    if found.no_image:
        parts.append(f"Image:\n- {post_check.NO_IMAGE} (offer to make it once the text is right; generate_image does it)")
    parts.append(fixes)
    parts.append(notebook)
    return ToolOutcome.text("\n\n".join(parts), summary=f"Found {count} thing{'s' if count != 1 else ''} to look at")


# ---------------------------------------------------------------------------
# making a post (asks first)


def _names(files: list[dict[str, Any]]) -> str:
    names = [f"“{f['name']}”" for f in files]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _reference_files(ctx: ToolContext, given: list[dict[str, Any]] | None) -> list[dict[str, Any]] | ToolOutcome:
    """The files to use as a post's sources, as the writer reads them: {file_id, name, text}, the text taken from the
    parts asked for (else from the start), at most FILE_SOURCE_CHARS. Only this chat's files."""
    wanted: dict[int, list[int]] = {}
    for g in given or []:
        wanted.setdefault(g["file_id"], []).extend(g.get("parts") or [])
    if not wanted:
        return []
    with store.get_session() as s:
        rows = {
            f.id: f for f in s.query(AgentFile).filter(
                AgentFile.id.in_(list(wanted)), AgentFile.conversation_id == ctx.conversation_id,
                AgentFile.user_id == ctx.user_id,
            )
        }
        found = {i: (f.name, f.text or "") for i, f in rows.items()}
    out: list[dict[str, Any]] = []
    for file_id, parts_wanted in wanted.items():
        if file_id not in found:
            return ToolOutcome.error(f"There is no file {file_id} in this chat.")
        name, text = found[file_id]
        parts = chat_files.split_parts(text)
        beyond = [p for p in parts_wanted if p > len(parts)]
        if beyond:
            return ToolOutcome.error(f"“{name}” has {len(parts)} part(s): there is no part {beyond[0]}.")
        chosen = sorted(set(parts_wanted)) or list(range(1, len(parts) + 1))
        picked = "\n\n".join(parts[p - 1] for p in chosen)[: cites.FILE_SOURCE_CHARS].strip()
        if not picked:
            return ToolOutcome.error(f"“{name}” has no text to use.")
        out.append({"file_id": file_id, "name": name, "text": picked})
    return out


def _new_topic(a: dict[str, Any]) -> dict[str, str] | ToolOutcome | None:
    """generate_post's new_topic, tidied, or what is wrong with it."""
    given = a.get("new_topic")
    if not given:
        return None
    topic = {k: " ".join(str(given.get(k) or "").split()) for k in ("title", "caption", "brief")}
    for key, limit in NEW_TOPIC_LIMITS.items():
        if not topic[key]:
            return ToolOutcome.error(f"new_topic.{key} is empty.")
        if len(topic[key]) > limit:
            return ToolOutcome.error(f"new_topic.{key} is too long (at most {limit} characters).")
    topic["industry"] = (given.get("industry") or "").strip() or DEFAULT_INDUSTRY
    return topic


def _generate_plan(ctx: ToolContext, a: dict[str, Any]):
    """(files, new topic or None) for generate_post, or what is wrong: checked for the card and again when it runs
    (a file may have been removed in between)."""
    if (a.get("topic_id") is not None) == bool(a.get("new_topic")):
        return ToolOutcome.error("Give one of topic_id and new_topic (new_topic is for a post made from files only).")
    new = _new_topic(a)
    if isinstance(new, ToolOutcome):
        return new
    files = _reference_files(ctx, a.get("files"))
    if isinstance(files, ToolOutcome):
        return files
    if new is not None and not files:
        return ToolOutcome.error("new_topic is for a post made from files: give the files too.")
    return files, new


ANGLE_PARAM = {
    "type": "string",
    "description": "A content angle's title from the notebook, only when the person names one (\"make it by team\"); "
                   "leave it out and the Content Agent picks the angle that fits the sources",
}


def _asked_angle(a: dict[str, Any]) -> str | None | ToolOutcome:
    """The live content angle the person named (its exact title), None when they named none, or an error that lists
    the live ones."""
    asked = str(a.get("angle") or "").strip()
    if not asked:
        return None
    with store.get_session() as s:
        found, angles = find_angle(s, asked)
    if found is None:
        live = ", ".join(f"“{x.title}”" for x in angles) or "none yet"
        return ToolOutcome.error(f"There is no content angle called “{asked}” in the notebook. The live ones: {live}. "
                                 "Ask the person which one they mean, or leave angle out.")
    return found.title


def _default_count() -> int:
    """How many versions a new post gets when nobody says: the content setting (app/content_rules.py)."""
    with store.get_session() as s:
        return default_versions_per_post(s)


def _preview_generate(ctx: ToolContext, a: dict[str, Any]) -> ConfirmPreview | ToolOutcome:
    count = a.get("version_count") or _default_count()
    plan = _generate_plan(ctx, a)
    if isinstance(plan, ToolOutcome):
        return plan
    files, new = plan
    angle = _asked_angle(a)
    if isinstance(angle, ToolOutcome):
        return angle
    what = f"A one-page explainer post for {PLATFORM}, " + ("1 version" if count == 1 else f"{count} versions to choose from")
    what += f", in the content angle “{angle}”" if angle else ""
    wait = f"Takes 1–3 minutes. {IMAGE_AFTERWARDS}"
    from_files = f"From the {'file' if len(files) == 1 else 'files'} {_names(files)}" if files else ""
    if new is not None:
        return ConfirmPreview(
            title="Add a topic and make a post from it?",
            lines=[
                f"New topic: “{new['title']}” ({new['industry']}), added by hand by {ctx.user_name}",
                f"Caption: “{_short(new['caption'], 160)}”",
                from_files,
                what,
                wait,
            ],
        )
    with store.get_session() as s:
        topic = s.get(Topic, a["topic_id"])
        if topic is None:
            return ToolOutcome.error(f"There is no topic {a['topic_id']}. Use list_topics to find its id.")
        name = topic.topic_name
        existing = [
            (pid, status)
            for pid, status in s.query(Post.id, PostPlatform.status)
            .join(PostPlatform, PostPlatform.post_id == Post.id)
            .filter(Post.topic_id == topic.id)
            .order_by(Post.id)
        ]
    warnings = [f"This topic already has post {pid} ({status}); this makes another one." for pid, status in existing]
    return ConfirmPreview(
        title="Make a post from this topic?",
        lines=[
            f"Topic: “{name}” (topic {a['topic_id']})",
            *([f"Also {from_files[0].lower()}{from_files[1:]}"] if files else []),
            what,
            wait,
        ],
        warnings=warnings,
    )


@register(
    "generate_post",
    "Make a new LinkedIn post (a one-page explainer) from a topic, as the Content page's Generate does: the Content "
    "Agent writes the caption, the text on the image and hashtags from the topic's sources, and from files of this "
    "chat when you give them (files). For a post from files only, give new_topic instead of topic_id: it adds a topic "
    "by hand from what the files say. It writes 1 version unless the person asks for more (version_count, at most 5). "
    "The app asks the person to go ahead first, so call it only when they want a post. Check with search_posts first "
    "whether the topic already has one. It takes 1-3 minutes and makes no image (generate_image does, afterwards).",
    obj(
        {
            "topic_id": {"type": "integer"},
            "new_topic": NEW_TOPIC,
            "files": FILES,
            "version_count": {
                "type": "integer", "minimum": MIN_VERSIONS_PER_POST, "maximum": MAX_VERSIONS_PER_POST,
                "description": "How many versions to write; leave it out for 1, unless the person asked for more",
            },
            "angle": ANGLE_PARAM,
        },
        [],
    ),
    label=lambda a: (
        f"Making a post from topic {a['topic_id']}" if a.get("topic_id")
        else "Making a post from the files" if a.get("new_topic") else "Making a post"
    ),
    confirm=_preview_generate,
)
def t_generate_post(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    content = _content()
    cfg = content_config()
    count = a.get("version_count") or _default_count()
    plan = _generate_plan(ctx, a)
    if isinstance(plan, ToolOutcome):
        return plan
    files, new = plan
    angle = _asked_angle(a)
    if isinstance(angle, ToolOutcome):
        return angle
    user = current_user(ctx)
    topic_id = a.get("topic_id")
    added = ""
    if new is not None:
        from app.routers import topics as topics_router

        try:
            topic = topics_router.add_own_topic(
                topics_router.OwnTopicRequest(
                    industry=new["industry"], topic_name=new["title"], caption=new["caption"],
                    short_brief=new["brief"],
                ),
                user,
                new_industry=False,
            )
        except HTTPException as e:
            return _http(e)
        topic_id = topic["id"]
        added = f"Added topic {topic_id} “{topic['topic_name']}” by hand, from the files. "
    try:
        with progress.listen(ctx.step, ctx.step_note):  # each step shows on this call's row, and stays with it
            made = content._generate_for_topic(
                topic_id, PLATFORM, count, cfg, user, layout="auto", reference_files=files or None, angle=angle
            )
    except content._ContentGenerationError as e:
        return ToolOutcome.error(f"{added}The post could not be made: {e}")
    view = content.get_post(made["post_id"])
    pf = _linkedin(view) or {"versions": [], "status": DRAFTING}
    versions = pf.get("versions") or []
    sources = f" Its sources include {_names(files)}; they stay its sources for later changes." if files else ""
    why = {v.get("version_number"): v.get("angle_reason") for v in made.get("versions") or []}
    return ToolOutcome.text(
        f"{added}Made post {view['id']} from topic “{_title(view)}” with {len(versions)} version(s). It is in "
        f"{pf.get('status')}; no image yet.{sources} Open: /content/posts/{view['id']}\n\n"
        + "\n\n".join(_version_text(v, why.get(v.get("version_number"))) for v in versions)
        + "\n\nNext: run check_post on the version you would recommend and fix the caption and hashtag items it finds "
        "in that version itself (save_as \"current\"; no need to ask), then tell the person briefly "
        "what you made" + (" and which version you recommend and why." if len(versions) > 1 else "."),
        summary=f"Made post {view['id']} with {progress.count(len(versions), 'version')}",
        cards=[_card(view, pf, None, "made")],
    )


# ---------------------------------------------------------------------------
# changing a version (no card: the person chose how changes are saved, in the version itself or as a new one)


@register(
    "edit_post",
    "Change one version of a post by describing the change in plain words ('make the hook shorter', 'mention the "
    "release date from the source', 'drop the second section'), as the Content page's Edit with AI does. For a "
    "change to one paragraph only (the person names it or points at it), give its number in paragraph: the rest of "
    "the caption then stays word for word. save_as "
    "\"current\" changes that version itself (it keeps its image); \"new\" saves the change as a new version and "
    "leaves the old one as it was. To use facts from a file of this chat, give it in files: the editor can only use "
    "what its sources say. Only for posts not yet submitted for review (or sent back).",
    obj(
        {
            "post_id": {"type": "integer"},
            "version_number": {"type": "integer", "description": "The version to change"},
            "change_request": {"type": "string", "description": "What to change, in plain words"},
            "paragraph": {
                "type": "integer", "minimum": 1,
                "description": "Change only this paragraph of the caption, as numbered in the captions you are shown "
                               "([1] is the first line; every block counts). The other paragraphs, the hashtags and "
                               "the text on the image stay exactly as they are. Leave it out to change the whole "
                               "caption.",
            },
            "save_as": SAVE_AS,
            "remember": REMEMBER,
            "files": FILES,
        },
        ["post_id", "version_number", "change_request", "save_as"],
    ),
    label=lambda a: (
        f"Editing paragraph {a['paragraph']} of version {a['version_number']} (post {a['post_id']})"
        if a.get("paragraph") and a.get("post_id") and a.get("version_number")
        else f"Editing version {a['version_number']} of post {a['post_id']}"
        if a.get("post_id") and a.get("version_number") else "Editing the post"
    ),
)
def t_edit_post(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    request = " ".join(str(a.get("change_request") or "").split())
    if not request:
        return ToolOutcome.error("Say what to change in change_request.")
    if (done := _rounds_done(ctx, a["post_id"], a["version_number"])) is not None:
        return done
    ready = _editable(a["post_id"])
    if isinstance(ready, ToolOutcome):
        return ready
    paragraph = a.get("paragraph")
    before = _version(ready[1], a["version_number"])
    if paragraph is not None and before is not None:
        count = len(validation.paragraphs(before.get("caption") or ""))
        if not 1 <= paragraph <= count:
            return ToolOutcome.error(
                f"Version {a['version_number']} of post {a['post_id']} has {count} paragraphs ([1] is the first line): "
                f"there is no paragraph {paragraph}. read_post shows them numbered."
            )
    files = _reference_files(ctx, a.get("files"))
    if isinstance(files, ToolOutcome):
        return files
    content = _content()
    in_place = a["save_as"] == "current"

    fixing = ""

    def draft(text: str, done: bool) -> None:
        # The words so far, for the chat's live view of this call (its row, and the paragraph in the Post tab), and
        # the rules it is fixing when it writes them once more.
        ctx.emit(
            "draft", key=ctx.step_key, tool_use_id=ctx.tool_use_id, post_id=a["post_id"],
            version_number=a["version_number"], paragraph=paragraph, new_version=not in_place, text=text, done=done,
            **({"fixing": fixing} if fixing else {}),
        )

    def fix(problems: list[str]) -> None:
        nonlocal fixing
        fixing = _short("; ".join(problems), 200)
        draft("", False)

    draft("", False)
    try:
        view = content.edit_version(
            a["post_id"],
            content.EditVersionAIRequest(
                platform=PLATFORM, version_number=a["version_number"], change_request=request, in_place=in_place,
                paragraph=paragraph,
            ),
            current_user(ctx),
            reference_files=files or None,
            on_draft=draft,
            on_fixing=fix,
        )
    except HTTPException as e:
        return _locked(e, a) if in_place and e.status_code == 409 else _http(e)
    pf = _linkedin(view) or {}
    after = _version(pf, a["version_number"]) if in_place else _newest(pf)
    caption_was, caption_now = _words((before or {}).get("caption")), _words((after or {}).get("caption"))
    what = (
        f"Edited version {a['version_number']}: “{_short(request, 200)}”. The caption went from {caption_was} to "
        f"{caption_now} words."
    )
    if paragraph is not None:
        new_text = _paragraph_now(before, after, paragraph)
        old_text = (validation.paragraphs((before or {}).get("caption") or "") or [""])[paragraph - 1]
        what = (
            f"Changed paragraph {paragraph} of version {a['version_number']} only: “{_short(request, 200)}”. The other "
            f"paragraphs, the hashtags and the text on the image are as they were. Paragraph {paragraph} now reads: "
            f"“{_short(new_text, 600)}”. It went from {_words(old_text)} to {_words(new_text)} words, and the caption "
            f"from {caption_was} to {caption_now}: say so as it is. When you check it, fix only this paragraph and "
            "tell the person about anything else."
        )
    length = [p for p in (after or {}).get("validation_warnings") or [] if is_length_problem(p)]
    if length:
        what += (
            f" Its length is as this edit wrote it ({'; '.join(length)}): an edit is never written again for its "
            "length, since the person's request decides it. Don't change it back on your own; tell the person and offer "
            "to adjust it."
        )
    if files:
        what += f" {_names(files)} {'was' if len(files) == 1 else 'were'} used as sources too, and stay the post's sources."
    if in_place:
        return _edited(view, pf, a["version_number"], what, before, paragraph)
    return _changed(view, pf, what, before, paragraph)


def versions_kept(count: int) -> str:
    """What a fresh version leaves as it is, on its card: the post's versions so far."""
    if count == 1:
        return "version 1 stays as it is"
    if count == 2:
        return "versions 1 and 2 stay as they are"
    return f"versions 1 to {count} stay as they are"


def _preview_regenerate(ctx: ToolContext, a: dict[str, Any]) -> ConfirmPreview | ToolOutcome:
    ready = _editable(a["post_id"])
    if isinstance(ready, ToolOutcome):
        return ready
    view, pf = ready
    if _version(pf, a["version_number"]) is None:
        return ToolOutcome.error(f"Post {a['post_id']} has no version {a['version_number']}.")
    count = len(pf.get("versions") or [])
    angle = _asked_angle(a)
    if isinstance(angle, ToolOutcome):
        return angle
    return ConfirmPreview(
        title="Write a fresh version of this post?",
        lines=[
            f"Post {view['id']}: “{_title(view)}”",
            f"Adds version {count + 1}, written again from the topic and its sources; {versions_kept(count)}",
            *([f"In the content angle “{angle}”"] if angle else []),
            f"Takes 1–2 minutes. {IMAGE_AFTERWARDS}",
        ],
    )


@register(
    "regenerate_version",
    "Write one fresh version of a post from scratch (the Content Agent tries again from the same topic and "
    "sources), as the Content page's Regenerate does. It adds a new version and keeps the others, so use it only "
    "when the person asks for a fresh or new version, or agrees to one you offered - never to fix or change a "
    "version (edit_post does that, in the version itself or as the person chose). The app asks the person to go "
    "ahead first.",
    obj(
        {
            "post_id": {"type": "integer"},
            "version_number": {"type": "integer", "description": "The version to replace"},
            "angle": ANGLE_PARAM,
        },
        ["post_id", "version_number"],
    ),
    label=lambda a: f"Writing a fresh version of post {a['post_id']}" if a.get("post_id") else "Writing a fresh version",
    confirm=_preview_regenerate,
)
def t_regenerate_version(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    ready = _editable(a["post_id"])
    if isinstance(ready, ToolOutcome):
        return ready
    angle = _asked_angle(a)
    if isinstance(angle, ToolOutcome):
        return angle
    content = _content()
    try:
        with progress.listen(ctx.step, ctx.step_note):
            view = content.regenerate_version(
                a["post_id"],
                content.RegenerateVersionRequest(platform=PLATFORM, version_number=a["version_number"], angle=angle),
                current_user(ctx),
            )
    except HTTPException as e:
        return _http(e)
    pf = _linkedin(view) or {}
    newest = max(pf.get("versions") or [{}], key=lambda v: v.get("version_number") or 0)
    in_angle = f", in the page angle “{newest['angle']}”" if newest.get("angle") else ""
    return _changed(view, pf, f"Wrote a fresh version in place of version {a['version_number']}{in_angle}.")


@register(
    "set_hashtags",
    "Replace the hashtags of one version (3 to 5 tags tied to the topic; the # is optional). save_as \"current\" "
    "changes that version itself (only while it is not chosen or in review); \"new\" saves a new version with the same "
    "caption and the new hashtags.",
    obj(
        {
            "post_id": {"type": "integer"},
            "version_number": {"type": "integer"},
            "hashtags": {"type": "array", "items": STR, "minItems": 1, "maxItems": 10},
            "save_as": SAVE_AS,
            "remember": REMEMBER,
        },
        ["post_id", "version_number", "hashtags", "save_as"],
    ),
    label=lambda a: f"Changing the hashtags of post {a['post_id']}" if a.get("post_id") else "Changing hashtags",
)
def t_set_hashtags(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    if (done := _rounds_done(ctx, a["post_id"], a["version_number"])) is not None:
        return done
    ready = _editable(a["post_id"])
    if isinstance(ready, ToolOutcome):
        return ready
    content = _content()
    user = current_user(ctx)
    if a["save_as"] == "new":
        try:
            view = content.edit_version_manual(
                a["post_id"],
                content.EditVersionManualRequest(platform=PLATFORM, version_number=a["version_number"], hashtags=a["hashtags"]),
                user,
            )
        except HTTPException as e:
            return _http(e)
        return _changed(view, _linkedin(view) or {}, f"Saved version {a['version_number']} with new hashtags as a new version.")
    try:
        view = content.update_version_hashtags(
            a["post_id"],
            content.UpdateVersionHashtagsRequest(platform=PLATFORM, version_number=a["version_number"], hashtags=a["hashtags"]),
            user,
        )
    except HTTPException as e:
        return _locked(e, a) if e.status_code == 409 else _http(e)
    pf = _linkedin(view) or {}
    v = _version(pf, a["version_number"]) or {}
    tags = " ".join(v.get("hashtags") or [])
    return ToolOutcome.text(
        f"Version {a['version_number']} of post {view['id']} now has these hashtags: {tags or '(none)'}.",
        summary="Hashtags changed",
        cards=[_card(view, pf, a["version_number"], "hashtags")],
    )


# ---------------------------------------------------------------------------
# a version's image (asks first when it would replace one, or when the person didn't ask for it)

# The person asks for an image in their own words ("generate the image for post 79", "make a post and its picture").
# The "/" menu's command and the Post tab's button send such a message (frontend: components/assistant/commands.ts).
IMAGE_ASKED_RE = re.compile(
    r"\b(?:make|generate|create|design|add|need|want)\b[^.!?\n]{0,80}\b(?:images?|pictures?|visuals?)\b", re.IGNORECASE
)
IMAGE_NOT_ASKED_RE = re.compile(r"\b(?:no|not|without|never|don['’]?t)\b[^.!?\n]{0,40}\b(?:images?|pictures?|visuals?)\b",
                                re.IGNORECASE)


def _asked_for_image(ctx: ToolContext) -> bool:
    """The person's latest message asks for an image (the words of a paragraph they quoted don't count)."""
    with store.get_session() as s:
        message = (
            s.query(AgentMessage)
            .filter(AgentMessage.conversation_id == ctx.conversation_id, AgentMessage.role == "user")
            .order_by(AgentMessage.id.desc())
            .first()
        )
        blocks = list(message.content or []) if message is not None else []
    text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(">"))
    return bool(IMAGE_ASKED_RE.search(text)) and not IMAGE_NOT_ASKED_RE.search(text)


def _image_version(a: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | ToolOutcome:
    """(post, its LinkedIn part, the version) an image can be made for. A version a reviewer has in front of them, or
    has approved, keeps the image they saw."""
    view = _view(a["post_id"])
    if isinstance(view, ToolOutcome):
        return view
    pf = _linkedin(view)
    v = _version(pf, a["version_number"]) if pf else None
    if pf is None or v is None:
        return ToolOutcome.error(f"Post {a['post_id']} has no version {a['version_number']}. Use read_post to see its versions.")
    if v.get("status") not in EDITABLE:
        return ToolOutcome.error(
            f"Version {a['version_number']} of post {a['post_id']} is in {v.get('status')}: its image can be made only "
            "before it is submitted for review, or after a reviewer sends it back. Tell the person."
        )
    return view, pf, v


def _preview_image(ctx: ToolContext, a: dict[str, Any]) -> ConfirmPreview | ToolOutcome | None:
    ready = _image_version(a)
    if isinstance(ready, ToolOutcome):
        return ready
    view, _, v = ready
    replaces = bool(v.get("image_url"))
    if not replaces and _asked_for_image(ctx):
        return None
    number = a["version_number"]
    return ConfirmPreview(
        title="Make a new image for this version?" if replaces else "Make the image for this version?",
        lines=[
            f"Post {view['id']} · “{_title(view)}”, version {number}",
            "The branded one-page image, with the text of this version",
            "Takes about a minute.",
        ],
        warnings=[
            f"It replaces the image version {number} has now, with any changes made to it in the image editor."
        ] if replaces else [],
    )


@register(
    "generate_image",
    "Make the image of one version of a post, as the Content page's Generate image does: the branded one-page image "
    "with that version's own text on it and a new picture. It shows in the panel beside the chat. Call it straight "
    "away when the person asks for an image; otherwise only offer it. When the version already has an image, the app "
    "asks the person first, because the new one replaces it. The text on the image comes from the version and can't "
    "be given here. Takes about a minute. Only for versions not yet submitted for review (or sent back).",
    obj({"post_id": {"type": "integer"}, "version_number": {"type": "integer"}}, ["post_id", "version_number"]),
    label=lambda a: (
        f"Making the image of version {a['version_number']} (post {a['post_id']})"
        if a.get("post_id") and a.get("version_number") else "Making an image"
    ),
    confirm=_preview_image,
)
def t_generate_image(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    ready = _image_version(a)
    if isinstance(ready, ToolOutcome):
        return ready
    number = a["version_number"]
    content = _content()
    try:
        with progress.listen(ctx.step, ctx.step_note):
            view = content.generate_image(
                a["post_id"], content.GenerateImageRequest(platform=PLATFORM, version_number=number), current_user(ctx)
            )
    except HTTPException as e:
        return ToolOutcome.error(
            f"The image could not be made: {str(e.detail).rstrip('. ')}. Tell the person, and try again only if they "
            "ask."
        )
    pf = _linkedin(view) or {}
    return ToolOutcome.text(
        f"Made the image of version {number} of post {view['id']}. The person sees it in the panel beside the chat; "
        "you can't see it yourself, so don't describe it or say how it looks. They can change it in the image editor "
        f"on the Content page. Open: /content/posts/{view['id']}",
        summary=f"Made the image of version {number}",
        cards=[_card(view, pf, number, "image")],
    )


# ---------------------------------------------------------------------------
# submitting for review (asks first)


def _preview_submit(ctx: ToolContext, a: dict[str, Any]) -> ConfirmPreview | ToolOutcome:
    view = _view(a["post_id"])
    if isinstance(view, ToolOutcome):
        return view
    pf = _linkedin(view)
    v = _version(pf, a["version_number"]) if pf else None
    if pf is None or v is None:
        return ToolOutcome.error(f"Post {a['post_id']} has no version {a['version_number']}. Use read_post to see its versions.")
    if pf.get("approved_version"):
        return ToolOutcome.error(f"Post {a['post_id']} already has an approved version ({pf['approved_version']}).")
    if v.get("status") not in EDITABLE:
        return ToolOutcome.error(f"Version {a['version_number']} of post {a['post_id']} is already in {v.get('status')}.")
    checked = _check(a["post_id"], a["version_number"])
    found = [*checked[1].caption, *checked[1].image_text, *checked[1].sources] if isinstance(checked, tuple) else []
    # No image matters most to a reviewer, so it comes first and is never cut off.
    warnings = [f"No image yet: reviewers will see the text only. {NO_IMAGE_HINT}"] if not v.get("image_url") else []
    warnings += [f"The check found: {p}" for p in found[:WARNINGS_ON_CARD]]
    if len(found) > WARNINGS_ON_CARD:
        warnings.append(f"…and {len(found) - WARNINGS_ON_CARD} more from the check.")
    return ConfirmPreview(
        title="Send this version for review?",
        lines=[
            f"Post {view['id']} · “{_title(view)}”",
            f"Version {a['version_number']}: “{_short(v.get('caption'), 160)}”",
            "Marketing Heads and Admins are told to review it. Nothing is posted: Marketing reviews it, then the "
            "Director.",
        ],
        warnings=warnings,
    )


@register(
    "submit_for_review",
    "Send one version of a post to Marketing review, as the Content page does (it requests the version for approval "
    "and submits it). Marketing Heads and Admins are notified; nothing is posted. The app asks the person to go ahead "
    "first. Propose it only when the person asks for it or agrees, after check_post.",
    obj({"post_id": {"type": "integer"}, "version_number": {"type": "integer"}}, ["post_id", "version_number"]),
    label=lambda a: (
        f"Submitting version {a['version_number']} of post {a['post_id']}"
        if a.get("post_id") and a.get("version_number") else "Submitting for review"
    ),
    confirm=_preview_submit,
)
def t_submit_for_review(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    view = _view(a["post_id"])
    if isinstance(view, ToolOutcome):
        return view
    pf = _linkedin(view)
    v = _version(pf, a["version_number"]) if pf else None
    if pf is None or v is None:
        return ToolOutcome.error(f"Post {a['post_id']} has no version {a['version_number']}.")
    content = _content()
    user = current_user(ctx)
    try:
        if not v.get("is_chosen"):
            content.choose_version(
                a["post_id"], content.ChooseVersionRequest(platform=PLATFORM, version_number=a["version_number"]), user
            )
        view = content.submit_for_review(
            a["post_id"], content.SubmitForReviewRequest(platform=PLATFORM, version_number=a["version_number"]), user
        )
    except HTTPException as e:
        return _http(e)
    pf = _linkedin(view) or {}
    return ToolOutcome.text(
        f"Sent version {a['version_number']} of post {view['id']} to Marketing review; Marketing Heads and Admins were "
        f"notified. It is now in {pf.get('status')} and waits on the Approvals page. Open: /content/posts/{view['id']}",
        summary=f"Sent post {view['id']} for review",
        cards=[_card(view, pf, a["version_number"], "submitted")],
    )


# ---------------------------------------------------------------------------
# posting it on LinkedIn, now or at a time, and taking it off again

PICK_LIMIT = 20  # posts in the card when the person didn't say which one


@dataclass(frozen=True)
class _Approved:
    view: dict[str, Any]
    version: int
    text: str  # the caption and hashtags, as LinkedIn shows them
    scheduled_for: datetime | None


def _approved(post_id: int) -> _Approved | ToolOutcome:
    """The approved post that can be posted or scheduled now, with the text the Director approved, or why it can't be."""
    view = _view(post_id)
    if isinstance(view, ToolOutcome):
        return view
    pf = _linkedin(view)
    if pf is None:
        return ToolOutcome.error(f"Post {post_id} has no {PLATFORM} version.")
    if pf.get("status") == POSTED or pf.get("posted_at"):
        link = f" Its link: {pf['post_url']}" if pf.get("post_url") else ""
        return ToolOutcome.error(f"Not done: post {post_id} is already posted on LinkedIn.{link} Tell the person.")
    if pf.get("status") not in POSTABLE_STATUSES:
        return ToolOutcome.error(
            f"Not done: post {post_id} is in {pf.get('status')}. A post can be posted or scheduled only after Marketing "
            "and the Director approved it. Tell the person."
        )
    with store.get_session() as s:
        row = (
            s.query(PostPlatform).join(Platform, Platform.id == PostPlatform.platform_id)
            .filter(PostPlatform.post_id == post_id, Platform.name == PLATFORM).one()
        )
        chosen = (
            s.query(SelectedContent)
            .filter_by(post_id=post_id, platform_id=row.platform_id, version_number=pf.get("approved_version"))
            .order_by(SelectedContent.id.desc()).first()
        )
        if chosen is None:
            return ToolOutcome.error(f"Not done: post {post_id} has no approved version to post. Tell the person.")
        if not chosen.image_link or not resolve_generated_image_path(chosen.image_link).is_file():
            return ToolOutcome.error(
                f"Not done: the approved version of post {post_id} has no image, and a post goes on LinkedIn with one. "
                "Tell the person to make it on the Content page first."
            )
        last = linkedin_posting.latest_attempt(s, row.id)
        state = attempt_state(last.state, last.attempted_at) if last else None
        if state == ATTEMPT_SENDING:
            return ToolOutcome.error("Not done: the app is posting this post on LinkedIn right now. Tell the person.")
        if state == ATTEMPT_UNKNOWN:
            return ToolOutcome.error(
                "Not done: LinkedIn didn't confirm the last try, so the post may be there already. Tell the person to "
                "look on LinkedIn, and then to press Post on the Approved page: it lets them mark it as posted or try "
                "again."
            )
        text = linkedin.plain_text(chosen.caption, chosen.hashtags)
        if len(text) > linkedin.MAX_COMMENTARY_CHARS:
            return ToolOutcome.error(
                f"Not done: the caption and hashtags are longer than LinkedIn allows ({linkedin.MAX_COMMENTARY_CHARS:,} "
                "characters). Tell the person."
            )
        return _Approved(view, chosen.version_number, text, row.scheduled_for)


def _pick(purpose: str) -> ToolOutcome:
    """The posts to pick from when the person didn't name one, in a card: the approved ones, or the ones on LinkedIn."""
    statuses, what = (((POSTED,), "on LinkedIn") if purpose == "remove" else (POSTABLE_STATUSES, "approved and not posted yet"))
    found = read.find_posts([], statuses)
    if not found:
        return ToolOutcome.text(f"Nothing done: no post is {what}. Tell the person.", summary="No post to pick from")
    card = read.posts_card(purpose, found, PICK_LIMIT)
    return ToolOutcome.text(
        f"Nothing done yet: the person has to pick the post. These are {what}, newest first:\n"
        + "\n".join(f.line for f in found[:PICK_LIMIT]) + "\n\n" + read.SEEN_IN_CARD
        + " Say they can pick one there, and don't ask with ask_user. If they answer in words instead (its name, 'the "
        "first one'), call this again with that post's id, and with the time if they gave one.",
        summary=f"{len(found)} post{'' if len(found) == 1 else 's'} to pick from",
        cards=[card],
    )


def _posting_lines(found: _Approved) -> tuple[str, str]:
    """The post and what goes out, for its card."""
    return (f"Post {found.view['id']} · “{_title(found.view)}”",
            f"Version {found.version}, as the Director approved it, with its image:\n{found.text}")


def _named(action: str, a: dict[str, Any], rest: str = "") -> str:
    return f"{action} post {a['post_id']}{rest}" if a.get("post_id") else f"{action} the post{rest}"


def _preview_publish(ctx: ToolContext, a: dict[str, Any]) -> ConfirmPreview | ToolOutcome:
    if a.get("post_id") is None:
        return _pick("publish")
    found = _approved(a["post_id"])
    if isinstance(found, ToolOutcome):
        return found
    status = linkedin.status()
    if not status["can_post"]:
        return ToolOutcome.error(
            f"Not posted: the app can't post on LinkedIn now. {status.get('message') or ''} Tell the person; they can "
            "still post it by hand from the Approved page."
        )
    post, text = _posting_lines(found)
    return ConfirmPreview(
        title="Post this on LinkedIn now?",
        lines=[post, f"Posted on {account(status)}, where everyone can see it", text, "Takes about a minute."],
        warnings=[f"It is scheduled for {ist(found.scheduled_for)}. Posting it now replaces that."]
        if found.scheduled_for else [],
    )


@register(
    "publish_post",
    "Post an approved post on LinkedIn now, with the caption and image the Director approved, as Post on the Approved "
    "page does. Everyone on LinkedIn sees it. Anyone may, once Marketing and the Director approved it. The app shows what "
    "is posted, and where, and asks the person to go ahead first, so don't ask them yourself. Call it only when the "
    "person clearly asks to post an existing post on LinkedIn now; for a later time use schedule_post, to write a new "
    "post use generate_post, and for a video post_video. When they didn't say which post, call it straight away without "
    "an id: they get the approved posts in a card to pick from. Never pick one for them.",
    obj({"post_id": {"type": "integer"}}, []),
    label=lambda a: _named("Posting", a, " on LinkedIn"),
    confirm=_preview_publish,
)
def t_publish_post(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    from app.routers import linkedin as router

    if a.get("post_id") is None:
        return _pick("publish")
    found = _approved(a["post_id"])  # again: it may have changed while the card waited
    if isinstance(found, ToolOutcome):
        return found
    try:
        outcome = router.publish_post(a["post_id"], router.PublishRequest(), current_user(ctx))
    except HTTPException as e:
        return ToolOutcome.error(f"Not posted: {e.detail} Tell the person in plain words.")
    if outcome["state"] == "unknown":
        return ToolOutcome.error(
            "LinkedIn didn't confirm it, so the post may or may not be on LinkedIn. Don't call this again. Tell the "
            "person to look on LinkedIn, and then to press Post on the Approved page: it lets them mark it as posted or "
            "try again."
        )
    if outcome["state"] != "posted":
        return ToolOutcome.error(
            f"Not posted: LinkedIn refused it, and nothing is on LinkedIn. The reason: {outcome['message']} Tell the "
            "person in plain words, and don't try again unless they ask."
        )
    view = _view(a["post_id"])
    if isinstance(view, ToolOutcome):  # deleted meanwhile; it is on LinkedIn all the same
        view = found.view
    link = outcome.get("post_url")
    card = _card(view, _linkedin(view) or {}, found.version, "posted")
    if link:
        card["post_url"] = link
    return ToolOutcome.text(
        f"Post {view['id']} ({_title(view)}): {outcome['message']} Its link: {link or 'not known'}. The person sees it in "
        "a card. Say in one short sentence that it is on LinkedIn.",
        summary="Posted on LinkedIn",
        cards=[card],
    )


def _preview_schedule(ctx: ToolContext, a: dict[str, Any]) -> ConfirmPreview | ToolOutcome:
    if a.get("post_id") is None:
        return _pick("schedule")
    found = _approved(a["post_id"])
    if isinstance(found, ToolOutcome):
        return found
    when = asked_time(a)
    if isinstance(when, ToolOutcome):
        return when
    how, cant_now = at_that_time(linkedin.status())
    warnings = [cant_now] if cant_now else []
    if found.scheduled_for:
        warnings.append(f"It is scheduled for {ist(found.scheduled_for)} now. This changes the time.")
    post, text = _posting_lines(found)
    return ConfirmPreview(
        title="Change the time of this post?" if found.scheduled_for else "Schedule this post?",
        lines=[post, f"Time: {ist(when)}", how, text],
        warnings=warnings,
    )


@register(
    "schedule_post",
    "Schedule an approved post, or change its time: the app posts it on LinkedIn by itself at that time, with the caption "
    "and image the Director approved. Anyone may, once Marketing and the Director approved it. The app shows the time and "
    "the post and asks the person to go ahead first, so don't ask them yourself. Without a time, call it with the post "
    "only: it tells you the time now, and to ask the person. When they didn't say which post, call it straight away "
    "without an id: they get the approved posts in a card to pick from. For a video use schedule_video.",
    obj({"post_id": {"type": "integer"}, "time_ist": TIME_IST}, []),
    label=lambda a: _named("Scheduling", a),
    confirm=_preview_schedule,
)
def t_schedule_post(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    if a.get("post_id") is None:
        return _pick("schedule")
    found = _approved(a["post_id"])
    if isinstance(found, ToolOutcome):
        return found
    when = asked_time(a)  # again: the time may have passed while the card waited
    if isinstance(when, ToolOutcome):
        return when
    content = _content()
    try:
        view = content.schedule_post(
            a["post_id"], content.ScheduleRequest(platform=PLATFORM, scheduled_at_ist=a["time_ist"]), current_user(ctx)
        )
    except HTTPException as e:
        return ToolOutcome.error(f"Not scheduled: {e.detail} Tell the person in plain words.")
    return ToolOutcome.text(
        f"Scheduled post {view['id']} ({_title(view)}) for {ist(when)}. The person sees it in a card. Say the day and time "
        "in one short sentence, and that you will write here about two minutes after it whether it went out. They can ask "
        "for another time here, or cancel it on the Approved page.",
        summary=f"Scheduled for {ist(when)}",
        cards=[{**_card(view, _linkedin(view) or {}, found.version, "scheduled"), "scheduled_for": when.isoformat()}],
    )


def _posted(ctx: ToolContext, a: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]] | ToolOutcome:
    """(post, its LinkedIn part) of the post to delete from LinkedIn, or why it can't be."""
    if ctx.user_role not in LINKEDIN_REMOVE_ROLES:  # the router's own role check doesn't run when it's called from here
        return ToolOutcome.error("Not deleted: only a Marketing Head, a Director or an Admin can take a post off "
                                 "LinkedIn. Tell the person to ask one of them.")
    if a.get("post_id") is None:
        return _pick("remove")
    view = _view(a["post_id"])
    if isinstance(view, ToolOutcome):
        return view
    pf = _linkedin(view)
    if pf is None or not pf.get("posted_at"):
        return ToolOutcome.error(f"Not deleted: post {a['post_id']} isn't on LinkedIn from the app. Tell the person.")
    with store.get_session() as s:
        known_id = (
            s.query(PostPlatform.platform_post_id).join(Platform, Platform.id == PostPlatform.platform_id)
            .filter(PostPlatform.post_id == a["post_id"], Platform.name == PLATFORM).scalar()
        )
    if linkedin.deletable_urn(known_id, pf.get("post_url")) is None:
        return ToolOutcome.error(
            "Not deleted: it was posted by hand, so the app doesn't know which LinkedIn post it is. Tell the person to "
            "delete it on LinkedIn themselves, and then to press Move back on the Approved page, which puts it back in "
            "Ready to post in the app."
        )
    return view, pf


def _preview_remove(ctx: ToolContext, a: dict[str, Any]) -> ConfirmPreview | ToolOutcome:
    found = _posted(ctx, a)
    if isinstance(found, ToolOutcome):
        return found
    view, pf = found
    by = f" by {pf['posted_by']}" if pf.get("posted_by") else ""
    return ConfirmPreview(
        title="Delete this post from LinkedIn?",
        lines=[
            f"Post {view['id']} · “{_title(view)}”",
            f"Posted {ist(datetime.fromisoformat(pf['posted_at']))}{by}",
            "In the app it goes back to Ready to post, so it can be posted again",
        ],
        warnings=["The post is deleted on LinkedIn with its likes and comments. They can't be brought back."],
    )


@register(
    "remove_post_from_linkedin",
    "Delete a posted post from LinkedIn; in the app it goes back to Ready to post. Only for a Marketing Head, a Director "
    "or an Admin. The app shows which post and asks the person to go ahead first, so don't ask them that yourself. Call "
    "it only when the person clearly asks to delete or remove a post from LinkedIn. When they didn't say which one, call "
    "it straight away without an id: they get the posted ones in a card to pick from. Never pick one for them. For a "
    "video use remove_video_from_linkedin.",
    obj({"post_id": {"type": "integer"}}, []),
    label=lambda a: _named("Deleting", a, " from LinkedIn"),
    confirm=_preview_remove,
)
def t_remove_post_from_linkedin(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    from app.routers import linkedin as router

    found = _posted(ctx, a)  # again: it may have changed while the card waited
    if isinstance(found, ToolOutcome):
        return found
    view, pf = found
    try:
        router.remove_post(a["post_id"], router.RemoveRequest(), current_user(ctx))
    except HTTPException as e:
        return ToolOutcome.error(f"Not deleted: {e.detail} Tell the person in plain words.")
    now = _view(a["post_id"])
    if isinstance(now, ToolOutcome):  # deleted in the app meanwhile
        now = view
    return ToolOutcome.text(
        f"Deleted post {view['id']} ({_title(view)}) from LinkedIn. It is back in Ready to post in the app, not "
        "scheduled. Say so in one short sentence.",
        summary="Deleted from LinkedIn",
        cards=[_card(now, _linkedin(now) or pf, pf.get("approved_version"), "removed")],
    )
