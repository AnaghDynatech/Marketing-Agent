"""Content Agent endpoints: turn a chosen topic into platform-ready post
versions (caption, hashtags, image text, post description), per the
architecture doc's Content Agent spec, then let the user pick one version.

Mirrors research.py's bookkeeping pattern: every generation is tracked as a
`jobs` row and an `audit_log` entry, even though it runs synchronously inside
the request (the Content agent finishes in a few seconds, same reasoning as
Research).
"""
from __future__ import annotations

import base64
import logging
import re
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_
from sqlalchemy.orm import aliased, load_only
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

from app import linkedin
from app.auth import CurrentUser, get_current_user, require_roles
from app.db.models import (
    ApprovalRequest,
    Asset,
    AuditLog,
    Industry,
    Job,
    Notification,
    Platform,
    Post,
    PostAttempt,
    PostPlatform,
    PostVersion,
    SelectedContent,
    SourceItem,
    User,
    VideoTranscript,
)
from app.db.models import Source as SourceRow
from app.db.models import Topic as TopicRow
from app.content_rules import default_versions_per_post, find_angle, load_rules
from app.db.session import get_session
from app.routers.topics import topic_sources
from app.storage import resolve_asset_path, resolve_generated_image_path, save_generated_image
from app.workflow import (
    AWAITING,
    DRAFTING,
    POSTABLE_STATUSES,
    POSTED,
    LINKEDIN_REMOVE_ROLES,
    REVIEW_STATUSES,
    SCHEDULED,
    STAGE_DIRECTOR,
    STAGE_MARKETING,
    STAGE_ROLES,
    RequestInfo,
    another_version_approved,
    attempt_state,
    changes_requested,
    derive_status,
    parse_ist_schedule,
    review_refusal,
    stages_for_role,
    version_label,
    version_status,
)
from content_agent import citations as cites
from content_agent import progress, validation
from content_agent.config import MAX_VERSIONS_PER_POST, MIN_VERSIONS_PER_POST, load_config
from content_agent.page_angles import RECENT_POSTS
from content_agent.edit_client import EditLLM, EditLLMError, edit_caption_problems, without_source_link
from content_agent.llm_client import (
    DEFAULT_LAYOUT,
    ENABLED_LAYOUTS,
    LAYOUT_LABELS,
    ContentLLM,
    ContentLLMError,
    resolve_layout,
)
from visual_agent.compositor import RASTER_EXTENSIONS, render_layers
from visual_agent.config import load_image_prompt_config, load_visual_config
from visual_agent.one_pager import (
    ONE_PAGER_SIZE,
    choose_theme,
    compose_one_pager_background,
    is_guidelines_one_pager,
    one_pager_text,
    plan_one_pager,
)
from visual_agent.post_design import choose_design, compose_background, plan_design, post_text
from visual_agent.edit_agent import ImageEditAgent, ImageEditAgentError
from visual_agent.edit_prompt_client import EditPromptError, EditPromptLLM
from visual_agent.image_prompt_client import ImagePromptError, ImagePromptLLM
from visual_agent.visual_client import VisualAgent, VisualAgentError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/content", tags=["content"])

# How much of a video's transcript to hand the Content agent as extra
# grounding material - same order of magnitude as the Research agent's own
# excerpt bound (research_agent.config's RESEARCH_TRANSCRIPT_EXCERPT_CHARS).
_TRANSCRIPT_EXCERPT_CHARS = 1500


@router.get("/config")
def get_content_config() -> dict:
    """Fold lengths and other post-shape constants - the single source of
    truth the frontend reads instead of hardcoding a second copy."""
    return {
        "fold_desktop_chars": validation.FOLD_DESKTOP_CHARS,
        "fold_mobile_chars": validation.FOLD_MOBILE_CHARS,
        "max_caption_chars": validation.MAX_CAPTION_CHARS,
        "min_versions_per_post": MIN_VERSIONS_PER_POST,
        "max_versions_per_post": MAX_VERSIONS_PER_POST,
        # How many versions Generate writes when nobody says: the content setting (app/content_rules.py; until someone
        # changes it, CONTENT_VERSIONS_PER_POST, 1 by default).
        "default_versions_per_post": _default_versions(),
        # Only the layouts the app offers today (one-pagers, 18 Dec 2026); "auto" gets the default.
        "layouts": list(ENABLED_LAYOUTS),
        "default_layout": DEFAULT_LAYOUT,
        "layout_labels": LAYOUT_LABELS,
    }


class GenerateContentRequest(BaseModel):
    topic_ids: list[int] = Field(..., min_length=1)
    platform: str = "LinkedIn"
    version_count: int | None = Field(None, ge=MIN_VERSIONS_PER_POST, le=MAX_VERSIONS_PER_POST)
    layout: str = "auto"

    @field_validator("layout")
    @classmethod
    def _valid_layout(cls, value: str) -> str:
        if value not in ("auto", *ENABLED_LAYOUTS):
            raise ValueError(f"layout must be 'auto' or one of {list(ENABLED_LAYOUTS)}")
        return value


def _review_state(versions: list[PostVersion], requests: list[ApprovalRequest], platform_status: str) -> dict[int, dict]:
    """Per version number: where the version is (app.workflow.version_status), the stage of its open review, and the
    review that sent it back if that is why it is in Drafting. `requests` oldest first."""
    by_version: dict[int, list[ApprovalRequest]] = {}
    for r in requests:
        by_version.setdefault(r.version_number, []).append(r)
    out: dict[int, dict] = {}
    for v in versions:
        own = by_version.get(v.version_number, [])
        pending = next((r for r in own if r.status == "pending"), None)
        status = version_status(
            approved=v.is_approved,
            platform_status=platform_status,
            chosen=v.is_chosen,
            pending_stage=pending.stage if pending else None,
        )
        sent_back = own[-1] if changes_requested(status, [RequestInfo(r.stage, r.status) for r in own]) else None
        out[v.version_number] = {"status": status, "review_stage": pending.stage if pending else None, "sent_back": sent_back}
    return out


def _version_dict(
    v: PostVersion, state: dict | None = None, names: dict[int, str] | None = None, cited: dict | None = None
) -> dict:
    state = state or {"status": DRAFTING, "review_stage": None, "sent_back": None}
    sent_back: ApprovalRequest | None = state["sent_back"]
    return {
        "version_number": v.version_number,
        "caption": v.caption,
        "hashtags": v.hashtags,
        "image_text": v.image_text,
        "post_description": v.post_description,
        "facts_used": v.facts_used,
        "unsupported_snippets": v.unsupported_snippets,
        "grounding_warning": v.grounding_warning,
        "validation_warnings": v.validation_warnings,
        "image_brief": v.image_brief,
        "image_url": f"/content/images/{v.image_link}" if v.image_link else None,
        "background_image_link": v.background_image_link,
        "image_layers": v.image_layers,
        "is_chosen": v.is_chosen,
        "is_approved": v.is_approved,
        # Where this version is in the review (each version is reviewed on its own) and, while it is back in
        # Drafting because a reviewer sent it back, who did and why.
        "status": state["status"],
        "review_stage": state["review_stage"],
        "pending_approval": state["review_stage"] is not None,
        "changes_requested": (
            {
                "stage": sent_back.stage,
                "reviewed_by": (names or {}).get(sent_back.reviewed_by_id),
                "reviewed_at": sent_back.reviewed_at.isoformat() if sent_back.reviewed_at else None,
                "comment": sent_back.review_note,
            }
            if sent_back
            else None
        ),
        "layout": v.layout,
        # The page angle the Content Agent wrote this version's page in (content_agent/page_angles.py); None before
        # 24 Dec 2026 or when no angle was live.
        "angle": v.angle,
        "graphic": v.graphic,
        "missing_info": v.missing_info,
        "visual_direction": v.visual_direction,
        "source_page_used": v.source_page_used,
        "source_status": v.source_status,
        # Which line of the caption and of the text on the image is taken from where, and the numbered sources
        # those lines point to (content_agent/citations.py). Empty for versions made before 15 Dec 2026, for a topic
        # with no source, and for a hand edit of a version that had none.
        "sources": list((cited or {}).get("sources") or []),
        "citations": list((cited or {}).get("citations") or []),
    }


_MAX_BLOGS_PER_SOURCE = 3


def _blogs_of(session, sources: list[dict]) -> dict[str, list[str]]:
    """article link -> the addresses of the blog sources it may come from, the likeliest first: the one the Research
    Agent's fetch log (source_items) says it was fetched from (none when that source is not a blog); when the log does
    not have it (the log misses some runs' articles), the blog sources of its category (the source name a topic keeps
    with each article). Articles from elsewhere (a web search) have none."""
    urls = [str(s["url"]) for s in sources if s.get("url")]
    if not urls:
        return {}
    logged = {
        item_url: [blog_url] if source_type == "blog" else []
        for item_url, source_type, blog_url in (
            session.query(SourceItem.url, SourceRow.source_type, SourceRow.url)
            .join(SourceRow, SourceRow.id == SourceItem.source_id)
            .filter(SourceItem.url.in_(urls))
        )
    }
    by_category: dict[str, list[str]] = {}
    for category, blog_url in (
        session.query(SourceRow.category, SourceRow.url).filter(SourceRow.source_type == "blog").order_by(SourceRow.id)
    ):
        by_category.setdefault(category, []).append(blog_url)
    out: dict[str, list[str]] = {}
    for s in sources:
        url = str(s.get("url") or "")
        blogs = logged[url] if url in logged else by_category.get(str(s.get("source") or ""), [])
        if url and blogs:
            out[url] = blogs[:_MAX_BLOGS_PER_SOURCE]
    return out


def post_reference_files(session, post_id: int) -> list[dict]:
    """The files from an Assistant chat that a post is also made from ({file_id, name, text}; the latest record)."""
    row = (
        session.query(AuditLog.details)
        .filter(
            AuditLog.action == cites.FILES_RECORD_ACTION,
            AuditLog.entity_type == cites.FILES_RECORD_ENTITY,
            AuditLog.entity_id == str(post_id),
        )
        .order_by(AuditLog.id.desc())
        .first()
    )
    return [f for f in ((row[0] or {}).get("files") or []) if f.get("text")] if row else []


def _with_files(session, post_id: int | None, files: list[dict] | None) -> list[dict]:
    """The post's files with `files` added (a file given again replaces its earlier text), the newest
    MAX_FILE_SOURCES."""
    new = list(files or [])
    ids = {f.get("file_id") for f in new}
    saved = post_reference_files(session, post_id) if post_id else []
    return ([f for f in saved if f.get("file_id") not in ids] + new)[-cites.MAX_FILE_SOURCES:]


def save_reference_files(session, post_id: int, files: list[dict] | None, user_id: int | None) -> None:
    """Adds `files` ({file_id, name, text}) to the post's files, so its later edits and fresh versions read them too
    (in audit_log, with no table change; app/activity.py leaves the row out of the log)."""
    if not files:
        return
    session.add(
        AuditLog(
            user_id=user_id,
            action=cites.FILES_RECORD_ACTION,
            entity_type=cites.FILES_RECORD_ENTITY,
            entity_id=str(post_id),
            details={"files": _with_files(session, post_id, files)},
        )
    )


def _citable_sources(
    session, topic: TopicRow | None, post_id: int | None = None, files: list[dict] | None = None
) -> list[dict]:
    """The sources a post's lines can be taken from, main first and numbered as on the Topics page: every article
    the topic is built from (topics.topic_sources), each with the words the Research agent quoted from it (`known`,
    used when its page cannot be read), the blogs it may come from (`feed_of`, _blogs_of: their feeds are read when
    the article's page cannot be; content_agent/llm_client.py read_article_from_feed) and, for a video, its
    transcript as its text;
    for a topic added by hand, also the text its author typed. Then the files from an Assistant chat: the post's own
    (`post_id`, post_reference_files) and any new ones (`files`). The Content and Edit agents read the pages
    (content_agent/citations.py)."""
    out = _topic_sources_for_post(session, topic)
    for f in _with_files(session, post_id, files):
        out.append({"source": cites.FILE_SOURCE, "title": f.get("name") or "File", "url": None, "published": None,
                    "is_primary": not out, "text": str(f.get("text") or "")[: cites.FILE_SOURCE_CHARS]})
    return out


def _topic_sources_for_post(session, topic: TopicRow | None) -> list[dict]:
    """The topic's part of _citable_sources."""
    if topic is None:
        return []
    sources, topic_citations = topic_sources(session, topic)
    blogs = _blogs_of(session, sources)
    out: list[dict] = []
    for s in sources:
        url = s.get("url")
        if not url:
            continue
        entry = {
            **s,
            "known": [x["quote"] for c in topic_citations for x in c.get("support") or [] if x.get("url") == url],
        }
        if url in blogs:
            entry["feed_of"] = blogs[url]
        video = session.query(VideoTranscript).filter_by(video_url=url).one_or_none()
        if video is not None and video.has_transcript and video.transcript_text:
            entry["text"] = video.transcript_text[:_TRANSCRIPT_EXCERPT_CHARS]
        out.append(entry)
    if topic.is_own_topic:
        typed = "\n".join(filter(None, [topic.topic_name, topic.caption, topic.short_brief]))
        out.append({"source": "Topic added by hand", "title": topic.topic_name, "url": None, "published": None,
                    "is_primary": not out, "text": typed})
    return out


def _save_citations(session, version: PostVersion, user_id: int | None, sources: list | None,
                    citations: list | None) -> None:
    """Keeps a version's citations and numbered sources in audit_log (no table change), when it has them."""
    if not sources or citations is None:
        return
    session.flush()  # gives the new version its id
    session.add(
        AuditLog(
            user_id=user_id,
            action=cites.RECORD_ACTION,
            entity_type=cites.RECORD_ENTITY,
            entity_id=str(version.id),
            details={"sources": sources, "citations": citations},
        )
    )


def _citation_records(session, version_ids: list[int]) -> dict[int, dict]:
    """version id -> {sources, citations}, for the versions that have them."""
    if not version_ids:
        return {}
    rows = (
        session.query(AuditLog.entity_id, AuditLog.details)
        .filter(
            AuditLog.action == cites.RECORD_ACTION,
            AuditLog.entity_type == cites.RECORD_ENTITY,
            AuditLog.entity_id.in_([str(i) for i in version_ids]),
        )
        .order_by(AuditLog.id)
        .all()
    )
    return {int(entity_id): dict(details or {}) for entity_id, details in rows}  # the latest record wins


def _pick_brand_logo(session) -> Asset | None:
    """The one "logo"-type asset that is always composited onto every post,
    unconditionally (no keyword matching, unlike other_assets). When more
    than one logo has been uploaded (e.g. a replacement), prefer the most
    recently uploaded one that Pillow can actually composite (a raster
    image); an SVG/font logo is picked only as a last resort, so it stays
    the "brand name" source but is silently skipped at compositing time,
    exactly like today. This way uploading a new PNG/JPG logo through the
    UI immediately takes over as the active logo with no extra step."""
    logos = session.query(Asset).filter_by(asset_type="logo").order_by(Asset.created_at.desc()).all()
    for logo in logos:
        if (logo.file_extension or "") in RASTER_EXTENSIONS:
            return logo
    return logos[0] if logos else None


def _post_context(session, post: Post) -> dict:
    """Everything the Image/Edit agents need about a post's own topic,
    brand and other uploaded assets, gathered once so every endpoint that
    may regenerate an image fetches it the same way."""
    topic = session.get(TopicRow, post.topic_id) if post.topic_id else None
    industry = session.get(Industry, post.industry_id) if post.industry_id else None
    brand = _pick_brand_logo(session)
    other_assets = [
        {
            "name": a.name,
            "asset_type": a.asset_type,
            "description": a.description,
            "file_link": a.file_link,
        }
        for a in session.query(Asset).filter(Asset.asset_type != "logo").order_by(Asset.id).all()
    ]
    source_link = topic.source_link if topic else None
    return {
        "topic_name": topic.topic_name if topic else "(own topic, no linked research topic)",
        "caption": topic.caption if topic else "",
        "short_brief": topic.short_brief if topic else "",
        "source_link": source_link,
        "industry_name": industry.name if industry else "unknown",
        "brand_name": brand.name if brand else "the company",
        "brand_file_link": brand.file_link if brand else None,
        "other_assets": other_assets,
    }


_WORD_RE = re.compile(r"[A-Za-z0-9]+")


def _asset_matches_topic(asset: dict, topic_text: str) -> bool:
    """Automatic, deterministic relevance check - no LLM judgement, so it
    can never be talked into attaching the wrong asset. An asset applies to
    a post when a meaningful word (4+ letters, to skip noise like "the"/
    "for") from its own name or the description the uploader wrote is
    actually present in that post's own topic/caption/hashtags/image text.

    A person's photo (asset_type "person") is different: it goes on a post
    only when the post names that person - two words of the asset's name
    next to each other ("Mehul Thacker"), or its only word - and never
    because of its description. A description says when to use an asset
    ("Use only on posts that feature ..."), and its ordinary words ("that",
    "feature", "posts") are in almost every post, which put the photo on
    nearly every image (15 Dec 2026)."""
    if asset.get("asset_type") == "person":
        name = [w.lower() for w in _WORD_RE.findall(asset.get("name") or "")]
        text = f" {' '.join(w.lower() for w in _WORD_RE.findall(topic_text))} "
        return any(f" {p} " in text for p in [f"{a} {b}" for a, b in zip(name, name[1:])] or name)
    topic_words = {w.lower() for w in _WORD_RE.findall(topic_text)}
    asset_text = f"{asset['name']} {asset.get('description') or ''}"
    asset_words = [w.lower() for w in _WORD_RE.findall(asset_text) if len(w) >= 4]
    return any(w in topic_words for w in asset_words)


def _pasteable_assets(session) -> list[dict]:
    """Every brand asset Pillow can actually open (not SVG/font/etc.),
    resolved to a real file path - plain data for ImageEditAgent, which
    stays DB/storage-agnostic (same reasoning as compositor.py's functions
    taking a Path instead of an asset row)."""
    return [
        {"id": a.id, "name": a.name, "description": a.description, "path": str(resolve_asset_path(a.file_link))}
        for a in session.query(Asset).all()
        if Path(a.file_link).suffix.lower().lstrip(".") in RASTER_EXTENSIONS
    ]


def _lookup_image_brief(session, post_id: int) -> str | None:
    """Phase 3: no longer depends on the frontend to supply image_brief -
    looks it up from this post's own most recent version with one stored,
    so the Edit Prompt agent can match the real established style even
    though the canvas never sends it (see the investigation report)."""
    version = (
        session.query(PostVersion)
        .filter(PostVersion.post_id == post_id, PostVersion.image_brief.isnot(None))
        .order_by(PostVersion.id.desc())
        .first()
    )
    return version.image_brief if version else None


def _image_size_from_config(value: str) -> tuple[int, int]:
    """"1024x1536" -> (1024, 1536); anything else (e.g. "auto") -> the square default."""
    try:
        width, height = (int(part) for part in value.lower().split("x"))
        if width > 0 and height > 0:
            return width, height
    except ValueError:
        pass
    return 1024, 1024


def _designs_in_use(session, post_id: int) -> list[str]:
    """The designs of this post's images (visual_agent/post_design.py, kept on each image's text panel layer), so a
    new image gets a different one."""
    rows = session.query(PostVersion.image_layers).filter(PostVersion.post_id == post_id).all()
    return [
        layer["design"]
        for (layers,) in rows
        for layer in layers or []
        if isinstance(layer, dict) and isinstance(layer.get("design"), str)
    ]


def _generate_image_for_post(
    *,
    industry_name: str,
    platform_name: str,
    topic_name: str,
    caption: str,
    short_brief: str,
    hashtags: list[str],
    image_text: str,
    brand_name: str,
    brand_file_link: str | None,
    other_assets: list[dict] | None = None,
    visual_direction: dict | None = None,
    graphic: dict | None = None,
    used_designs: list[str] | None = None,
    layout: str | None = None,
) -> tuple[str, str, list[dict], str]:
    """One post image. A one-pager in Marketing's guidelines structure (`layout` "one_pager" and an introduction with
    two sections, visual_agent/one_pager.py, 21 Dec 2026) gets the full 1080 x 1350 one-pager page - logo, Title and
    Subtitle beside the hero picture, the Introduction, Section 1's icon items, Section 2, the footer - in a colour
    theme the post's other images do not use (choose_theme), whatever size AZURE_OPENAI_IMAGE_SIZE gives; only the
    logo is placed on it, no other asset. Every other version gets the post design (visual_agent/post_design.py, 18
    Dec 2026): the picture in its own frame and the text beside it, so nothing ever covers the picture, in a design
    that changes from image to image - which side the text sits on, what it sits on and the frame's shape
    (choose_design, which avoids `used_designs`: the post's other images).

    The layout is planned first, so the picture is asked for in the shape of its frame (portrait beside the text,
    landscape above or below it); the image model (Visual Agent) paints only the picture, with no text, logo or
    asset in it. If the deployment refuses that size, the picture is made in the configured size and shown whole in
    its frame. The page with the framed picture is the version's background; the code draws the text panel, the
    logo, the headline, the key points and the call to action as real, independently editable layers
    (render_layers), so the canvas window's Layers tab can move, resize or delete any of them with no further AI
    call. Returns (image_brief, background_image_link, image_layers, image_link). Raises HTTPException(502) on a
    real model/service failure, same shape every image-generating endpoint already surfaces.

    The text: the headline and subheadline from image_text, key points, call to action and contact line from the
    graphic, and the Content agent's eye-catcher (visual_direction) as a small label. other_assets' file bytes are
    never sent to any model: an asset that matches the post (_asset_matches_topic) is pasted beside the logo by
    plain Pillow code, and an asset_type == "font" entry is used as the brand's own typeface instead of the bundled
    default, if one was uploaded."""
    topic_text = " ".join(filter(None, [topic_name, caption, short_brief, image_text, " ".join(hashtags or [])]))
    placed_assets: list[dict] = []
    font_path = None
    for asset in other_assets or []:
        extension = Path(asset["file_link"]).suffix.lower().lstrip(".")
        if asset.get("asset_type") == "font" and font_path is None:
            font_path = resolve_asset_path(asset["file_link"])
            continue
        if extension not in RASTER_EXTENSIONS:
            continue  # SVG/font/etc. can't be pixel-composited - reference only
        if not _asset_matches_topic(asset, topic_text):
            continue
        placed_assets.append(asset)

    progress.step("image_plan", "Laying out the page")
    direction = visual_direction or {}
    label = str(direction.get("eye_catcher_text") or "") if direction.get("eye_catcher_needed") else ""
    visual_config = load_visual_config()
    logo_path = resolve_asset_path(brand_file_link) if brand_file_link else None
    if layout == "one_pager" and is_guidelines_one_pager(graphic):
        theme = choose_theme(used_designs or ())
        plan = plan_one_pager(one_pager_text(graphic, image_text, label), theme, brand_file_link=brand_file_link,
                              logo_path=logo_path, size=ONE_PAGER_SIZE, font_path=font_path)
        design_key = theme.design

        def compose(picture: bytes) -> bytes:
            return compose_one_pager_background(picture, plan)
    else:
        page = _image_size_from_config(visual_config.image_size)
        design = choose_design(used_designs or (), size=page)
        assets = [(a["file_link"], resolve_asset_path(a["file_link"])) for a in placed_assets]
        plan = plan_design(post_text(graphic, image_text, label), design, brand_file_link=brand_file_link,
                           logo_path=logo_path, assets=assets, size=page, font_path=font_path)
        design_key = design.key

        def compose(picture: bytes) -> bytes:
            return compose_background(picture, plan)
    if plan.left_out:
        logger.info("Post image (%s) left out what did not fit: %s", design_key, plan.left_out)
    wanted = "%dx%d" % plan.picture_size
    try:
        progress.step("image_brief", "Deciding what the picture shows")
        brief = ImagePromptLLM(load_image_prompt_config().azure).write_brief(
            industry=industry_name,
            platform=platform_name,
            topic_name=topic_name,
            caption=caption,
            short_brief=short_brief,
            hashtags=hashtags,
            brand_name=brand_name,
            visual_direction=visual_direction,
            picture_size=plan.picture_size,
        )
        visual_agent = VisualAgent(visual_config)
        progress.step("image_picture", "Making the picture")
        try:
            picture_bytes = visual_agent.generate_image(brief, size=wanted)
        except VisualAgentError as exc:
            if wanted == visual_config.image_size:
                raise
            logger.warning("Image size %s refused (%s); making the picture in the configured size", wanted, exc)
            picture_bytes = visual_agent.generate_image(brief)
    except (ImagePromptError, VisualAgentError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    progress.step("image_page", "Putting the text and the logo on the page")
    background_bytes = compose(picture_bytes)
    layers = plan.layers
    try:
        composite_bytes = render_layers(background_bytes, layers, resolve_asset_path, font_path)
    except Exception:
        logger.exception("Layer rendering failed; using the page with only its picture")
        composite_bytes = background_bytes

    background_image_link = save_generated_image(background_bytes)
    image_link = save_generated_image(composite_bytes)
    return brief, background_image_link, layers, image_link


def _default_versions() -> int:
    with get_session() as session:
        return default_versions_per_post(session)


@router.post("/generate")
def generate_content(
    payload: GenerateContentRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    config = load_config()
    version_count = payload.version_count or _default_versions()

    results: list[dict] = []
    for topic_id in payload.topic_ids:
        try:
            result = _generate_for_topic(
                topic_id, payload.platform, version_count, config, current_user, layout=payload.layout
            )
            results.append({"topic_id": topic_id, "ok": True, **result})
        except _ContentGenerationError as exc:
            results.append({"topic_id": topic_id, "ok": False, "error": str(exc)})

    return {"results": results}


class _ContentGenerationError(Exception):
    pass


def _run_content_llm(
    topic_id: int,
    platform_name: str,
    version_count: int,
    config,
    layout: str = "auto",
    existing_versions: list[dict] | None = None,
    post_id: int | None = None,
    reference_files: list[dict] | None = None,
    angle: str | None = None,
) -> tuple[list[dict], int, int]:
    """Looks up the topic/platform and calls the LLM. No DB writes beyond the
    lookup - callers decide what to persist (a brand-new post, or one
    appended version for Regenerate). The layout is always one the app
    offers (content_agent.llm_client.resolve_layout): today a one-pager.
    `existing_versions` ({headline, hook}): the post's versions, for Regenerate.
    `post_id`: the post being written again, whose files from an Assistant chat are sources too;
    `reference_files`: files for a new post ({file_id, name, text}; _citable_sources).
    `angle`: a content angle the person named (the Assistant), used for every version; without it the Content Agent
    picks each version's angle from the notebook's content angles (content_agent/page_angles.py)."""
    layout = resolve_layout(layout)
    with get_session() as session:
        topic = session.get(TopicRow, topic_id)
        if topic is None:
            raise _ContentGenerationError(f"topic {topic_id} not found")

        industry = session.get(Industry, topic.industry_id)
        platform = session.query(Platform).filter_by(name=platform_name).one_or_none()
        if platform is None:
            raise _ContentGenerationError(f"platform {platform_name!r} is not configured")
        if not platform.is_enabled:
            raise _ContentGenerationError(f"platform {platform_name!r} is not enabled yet")

        topic_name, topic_caption, topic_brief = topic.topic_name, topic.caption, topic.short_brief
        sources = _citable_sources(session, topic, post_id=post_id, files=reference_files)
        industry_id = topic.industry_id
        industry_name = industry.name if industry else "unknown"
        tone_rules = platform.tone_rules
        platform_id = platform.id
        rules = load_rules(session)  # the content settings and style notes people set (app/content_rules.py)
        # The notebook's content angles, the one the person asked for, and the latest posts' angles.
        asked, angles = find_angle(session, angle)
        if angle and asked is None:
            live = ", ".join(f'"{a.title}"' for a in angles) or "none"
            raise _ContentGenerationError(f"there is no content angle called {angle!r} in the notebook (live: {live})")
        recent = _recent_angles(session)

    try:
        llm = ContentLLM(config.azure)
        versions = llm.generate_versions(
            industry=industry_name,
            platform=platform_name,
            topic_name=topic_name,
            caption=topic_caption,
            short_brief=topic_brief,
            sources=sources,
            tone_rules=tone_rules,
            # No voice-guide asset upload/reader exists yet - wire this up
            # once that's built; the prompt handles its absence gracefully.
            voice_guide=None,
            version_count=version_count,
            layout=layout,
            existing_versions=existing_versions,
            # The topic's id turns the hook, close and footer styles: one research run's topics have consecutive ids,
            # so their posts spread evenly over the styles, and Regenerate continues the same post's order.
            rotation=topic_id,
            rules=rules,
            page_angles=angles,
            recent_angles=recent,
            asked_angle=asked.title if asked else None,
        )
    except ContentLLMError as exc:
        raise _ContentGenerationError(f"content generation failed: {exc}") from exc

    return versions, industry_id, platform_id


def _recent_angles(session) -> list[str]:
    """The page angles of the latest posts, newest first, one a post (its newest version's): the Content Agent avoids
    the first few when another angle fits as well, so pages don't all look alike (content_agent/page_angles.py)."""
    out: list[str] = []
    seen: set[int] = set()
    rows = (
        session.query(PostVersion.post_id, PostVersion.angle)
        .filter(PostVersion.angle.isnot(None))
        .order_by(PostVersion.id.desc())
        .limit(RECENT_POSTS * 6)
    )
    for post_id, angle in rows:
        if post_id not in seen and angle:
            seen.add(post_id)
            out.append(angle)
            if len(out) == RECENT_POSTS:
                break
    return out


def _generate_for_topic(
    topic_id: int,
    platform_name: str,
    version_count: int,
    config,
    current_user: CurrentUser,
    layout: str = "auto",
    reference_files: list[dict] | None = None,
    angle: str | None = None,
) -> dict:
    """Writes a new post from a topic. `reference_files` ({file_id, name, text}): files from an Assistant chat to use
    as sources too; they stay the post's sources (save_reference_files). `angle`: a content angle the person named."""
    with get_session() as session:
        topic = session.get(TopicRow, topic_id)
        if topic is None:
            raise _ContentGenerationError(f"topic {topic_id} not found")
        job = Job(job_type="content", industry_id=topic.industry_id, status="running")
        session.add(job)
        session.flush()
        job_id = job.id

    try:
        versions, industry_id, platform_id = _run_content_llm(
            topic_id, platform_name, version_count, config, layout=layout, reference_files=reference_files,
            angle=angle,
        )
    except _ContentGenerationError:
        with get_session() as session:
            job = session.get(Job, job_id)
            job.status = "failed"
            job.updated_at = datetime.now(tz=timezone.utc)
        raise

    progress.step("save", "Saving the post")
    with get_session() as session:
        post = Post(
            owner_id=current_user.id,
            industry_id=industry_id,
            topic_id=topic_id,
            status="Drafting",
        )
        session.add(post)
        session.flush()

        post_platform = PostPlatform(post_id=post.id, platform_id=platform_id, status="Drafting")
        session.add(post_platform)

        for i, v in enumerate(versions, start=1):
            v["version_number"] = i
            version = PostVersion(
                post_id=post.id,
                platform_id=platform_id,
                version_number=i,
                caption=v["caption"],
                hashtags=v["hashtags"],
                image_text=v["image_text"],
                post_description=v["post_description"],
                facts_used=v["facts_used"],
                unsupported_snippets=v["unsupported_snippets"],
                grounding_warning=v["grounding_warning"],
                validation_warnings=v["validation_warnings"],
                layout=v.get("layout"),
                graphic=v.get("graphic") or {},
                missing_info=v.get("missing_info") or [],
                visual_direction=v.get("visual_direction") or {},
                source_page_used=v.get("source_page_used") or False,
                source_status=v.get("source_status"),
                angle=v.get("angle"),
            )
            session.add(version)
            _save_citations(session, version, current_user.id, v.get("citation_sources"), v.get("citations"))

        job = session.get(Job, job_id)
        job.status = "succeeded"
        job.updated_at = datetime.now(tz=timezone.utc)
        job.post_id = post.id

        details = {"topic_id": topic_id, "platform": platform_name, "version_count": len(versions)}
        if any(v.get("angle") for v in versions):
            details["angles"] = [{"angle": v.get("angle"), "why": v.get("angle_reason")} for v in versions]
        if reference_files:
            details["files"] = [f.get("name") for f in reference_files]
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="content_generate",
                entity_type="post",
                entity_id=str(post.id),
                details=details,
            )
        )
        save_reference_files(session, post.id, reference_files, current_user.id)
        session.flush()
        post_id = post.id

    return {
        "post_id": post_id,
        "platform": platform_name,
        "versions": versions,
    }


def _review_versions(versions: list[PostVersion], requests: list[ApprovalRequest], platform_status: str) -> list[dict]:
    """The versions that are requested or in review (Awaiting / Marketing / Director approval), oldest version first."""
    state = _review_state(versions, requests, platform_status)
    return [
        {"version_number": v.version_number, "status": state[v.version_number]["status"]}
        for v in versions
        if state[v.version_number]["status"] in REVIEW_STATUSES
    ]


@router.get("/posts")
def list_posts(topic_id: int | None = None, industry: str | None = None) -> list[dict]:
    with get_session() as session:
        query = session.query(Post, TopicRow.topic_name).outerjoin(TopicRow, TopicRow.id == Post.topic_id)
        if topic_id is not None:
            query = query.filter(Post.topic_id == topic_id)
        if industry:
            query = query.join(Industry, Industry.id == Post.industry_id).filter(Industry.name == industry)

        posts = query.order_by(Post.created_at.desc()).all()
        # The database is remote (about a quarter of a second a query), so nothing here is read post by post: one query
        # for every post's platforms, one for the reviews (which Drafting posts were sent back with comments) and one
        # for the versions in the workflow (requested, in review or approved): each version in review is its own card.
        platforms_by_post: dict[int, list[tuple[PostPlatform, str]]] = {}
        reviews_by_pp: dict[tuple[int, int], list[ApprovalRequest]] = {}
        workflow_versions: dict[tuple[int, int], list[PostVersion]] = {}
        if posts:
            post_ids = [p.id for p, _ in posts]
            for pp, platform_name in (
                session.query(PostPlatform, Platform.name)
                .join(Platform, Platform.id == PostPlatform.platform_id)
                .filter(PostPlatform.post_id.in_(post_ids))
                .order_by(PostPlatform.id)
            ):
                platforms_by_post.setdefault(pp.post_id, []).append((pp, platform_name))
            for r in session.query(ApprovalRequest).filter(ApprovalRequest.post_id.in_(post_ids)).order_by(ApprovalRequest.id):
                reviews_by_pp.setdefault((r.post_id, r.platform_id), []).append(r)
            for v in (
                session.query(PostVersion)
                .options(  # not their captions and image layers
                    load_only(PostVersion.post_id, PostVersion.platform_id, PostVersion.version_number,
                              PostVersion.is_chosen, PostVersion.is_approved)
                )
                .filter(PostVersion.post_id.in_(post_ids), (PostVersion.is_chosen.is_(True)) | (PostVersion.is_approved.is_(True)))
                .order_by(PostVersion.version_number)
            ):
                workflow_versions.setdefault((v.post_id, v.platform_id), []).append(v)
        out = []
        for post, topic_name in posts:
            named = platforms_by_post.get(post.id, [])
            platforms = [pp for pp, _ in named]
            out.append(
                {
                    "id": post.id,
                    "topic_id": post.topic_id,
                    "topic_name": topic_name,
                    "owner_id": post.owner_id,
                    "status": post.status,
                    "changes_requested": any(
                        changes_requested(
                            pp.status, [RequestInfo(r.stage, r.status) for r in reviews_by_pp.get((post.id, pp.platform_id), [])]
                        )
                        for pp in platforms
                    ),
                    "created_at": post.created_at.isoformat() if post.created_at else None,
                    # On LinkedIn: only a Marketing Head, Director or Admin can delete it, and deleting it deletes it
                    # there too when the app knows its ID (removable_on_linkedin).
                    "on_linkedin": any(pp.posted_at is not None for pp in platforms),
                    "removable_on_linkedin": any(
                        pp.posted_at is not None and linkedin.deletable_urn(pp.platform_post_id, pp.post_url)
                        for pp in platforms
                    ),
                    "platforms": [
                        {
                            "platform": platform_name,
                            "status": pp.status,
                            "review_versions": _review_versions(
                                workflow_versions.get((post.id, pp.platform_id), []),
                                reviews_by_pp.get((post.id, pp.platform_id), []),
                                pp.status,
                            ),
                        }
                        for pp, platform_name in named
                    ],
                }
            )
        return out


@router.get("/posts/{post_id}")
def get_post(post_id: int) -> dict:
    # Four queries whatever the post holds: the database is remote (about a quarter of a second a query).
    first_by, second_by = aliased(User), aliased(User)
    names: dict[int, str] = {}

    def remember(*people: tuple[int | None, str | None]) -> None:
        names.update({uid: name for uid, name in people if uid is not None and name is not None})

    with get_session() as session:
        rows = (
            session.query(Post, TopicRow.topic_name, TopicRow.caption, PostPlatform, Platform.name, first_by.name,
                          second_by.name)
            .outerjoin(TopicRow, TopicRow.id == Post.topic_id)
            .outerjoin(PostPlatform, PostPlatform.post_id == Post.id)
            .outerjoin(Platform, Platform.id == PostPlatform.platform_id)
            .outerjoin(first_by, first_by.id == PostPlatform.scheduled_by_id)
            .outerjoin(second_by, second_by.id == PostPlatform.posted_by_id)
            .filter(Post.id == post_id)
            .order_by(PostPlatform.id)
            .all()
        )
        if not rows:
            raise HTTPException(status_code=404, detail="Post not found.")
        post, topic_name, topic_caption = rows[0][:3]
        versions_by_platform: dict[int, list[PostVersion]] = {}
        for v in session.query(PostVersion).filter_by(post_id=post.id).order_by(PostVersion.version_number):
            versions_by_platform.setdefault(v.platform_id, []).append(v)
        requests_by_platform: dict[int, list[ApprovalRequest]] = {}
        for r, requested_by, reviewed_by in (
            session.query(ApprovalRequest, first_by.name, second_by.name)
            .outerjoin(first_by, first_by.id == ApprovalRequest.requested_by_id)
            .outerjoin(second_by, second_by.id == ApprovalRequest.reviewed_by_id)
            .filter(ApprovalRequest.post_id == post.id)
            .order_by(ApprovalRequest.id)
        ):
            requests_by_platform.setdefault(r.platform_id, []).append(r)
            remember((r.requested_by_id, requested_by), (r.reviewed_by_id, reviewed_by))
        cited = _citation_records(session, [v.id for vs in versions_by_platform.values() for v in vs])

        platforms_out = []
        for _post, _topic, _caption, pp, platform_name, scheduled_by, posted_by in rows:
            if pp is None:  # a post without a platform
                continue
            remember((pp.scheduled_by_id, scheduled_by), (pp.posted_by_id, posted_by))
            versions = versions_by_platform.get(pp.platform_id, [])
            requests = requests_by_platform.get(pp.platform_id, [])
            state = _review_state(versions, requests, pp.status)
            pending = next((r for r in requests if r.status == "pending"), None)
            platforms_out.append(
                {
                    "platform": platform_name,
                    "status": pp.status,
                    "changes_requested": changes_requested(
                        pp.status, [RequestInfo(r.stage, r.status) for r in requests]
                    ),
                    "pending_stage": pending.stage if pending else None,
                    "approved_version": next((v.version_number for v in versions if v.is_approved), None),
                    "scheduled_for": pp.scheduled_for.isoformat() if pp.scheduled_for else None,
                    "scheduled_by": names.get(pp.scheduled_by_id),
                    "posted_at": pp.posted_at.isoformat() if pp.posted_at else None,
                    "posted_by": names.get(pp.posted_by_id),
                    "post_url": pp.post_url,
                    "reviews": [
                        {
                            "id": r.id,
                            "stage": r.stage,
                            "status": r.status,
                            "version_number": r.version_number,
                            "requested_by": names.get(r.requested_by_id),
                            "requested_at": r.requested_at.isoformat() if r.requested_at else None,
                            "reviewed_by": names.get(r.reviewed_by_id),
                            "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
                            "comment": r.review_note,
                        }
                        for r in requests
                    ],
                    "versions": [
                        _version_dict(v, state[v.version_number], names, cited.get(v.id)) for v in versions
                    ],
                }
            )

        return {
            "id": post.id,
            "owner_id": post.owner_id,
            "topic_id": post.topic_id,
            "topic_name": topic_name,
            "topic_caption": topic_caption,
            "status": post.status,
            "created_at": post.created_at.isoformat() if post.created_at else None,
            "platforms": platforms_out,
        }


@router.delete("/posts/{post_id}", status_code=204)
def delete_post(post_id: int, current_user: CurrentUser = Depends(get_current_user)) -> None:
    """Deletes a post and everything generated for it (all platforms, all
    versions, its reviews, its tries at publishing). The audit trail is kept, not deleted, as a record of what
    happened - only the content itself goes away.

    Anyone can delete a post that isn't on LinkedIn. One that is (Posted) only a Marketing Head, Director or Admin can
    delete, and the app deletes it on LinkedIn first when it knows its ID (it published it, or the link pasted with
    Mark as posted has one); if LinkedIn doesn't delete it, nothing is deleted. One posted by hand without such an ID
    stays on LinkedIn: the Content page says to delete it there."""
    with get_session() as session:
        post = session.get(Post, post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="Post not found.")
        posted = [
            (pp.platform_post_id, pp.post_url)
            for pp in session.query(PostPlatform).filter_by(post_id=post_id).all()
            if pp.posted_at is not None
        ]
    if posted and current_user.role not in LINKEDIN_REMOVE_ROLES:
        raise HTTPException(
            status_code=403, detail="Only a Marketing Head, Director or Admin can delete a post that is on LinkedIn."
        )
    deleted_on_linkedin = []
    for known_id, link in posted:  # outside any transaction: no row stays locked while LinkedIn answers
        try:
            if linkedin.delete_published(known_id, link):
                deleted_on_linkedin.append(linkedin.deletable_urn(known_id, link))
        except linkedin.LinkedInError as exc:
            raise HTTPException(
                status_code=502, detail=f"The post wasn't deleted, because LinkedIn didn't delete it there. {exc.message}"
            ) from exc

    with get_session() as session:
        post = session.get(Post, post_id)
        if post is None:  # someone else deleted it meanwhile
            return
        topic_id = post.topic_id
        title = _topic_label(session, post).strip('"')
        platform_row_ids = [pp_id for (pp_id,) in session.query(PostPlatform.id).filter_by(post_id=post_id).all()]
        if platform_row_ids:
            session.query(PostAttempt).filter(PostAttempt.post_platform_id.in_(platform_row_ids)).delete(
                synchronize_session=False
            )
        session.query(SelectedContent).filter_by(post_id=post_id).delete()
        session.query(ApprovalRequest).filter_by(post_id=post_id).delete()
        session.query(PostVersion).filter_by(post_id=post_id).delete()
        session.query(PostPlatform).filter_by(post_id=post_id).delete()
        session.query(Job).filter_by(post_id=post_id).delete()

        session.add(
            AuditLog(
                user_id=current_user.id,
                action="content_delete",
                entity_type="post",
                entity_id=str(post_id),
                details={"topic_id": topic_id, "title": title, "was_on_linkedin": bool(posted),
                         "deleted_on_linkedin": deleted_on_linkedin},
            )
        )
        session.delete(post)


class ChooseVersionRequest(BaseModel):
    platform: str
    version_number: int


def _load_post_platform(session, post_id: int, platform_name: str):
    """(post, platform, post_platform, versions) for one post on one platform, or the matching 404."""
    post = session.get(Post, post_id)
    if post is None:
        raise HTTPException(status_code=404, detail="Post not found.")
    platform = session.query(Platform).filter_by(name=platform_name).one_or_none()
    if platform is None:
        raise HTTPException(status_code=404, detail=f"Platform {platform_name!r} not found.")
    post_platform = session.query(PostPlatform).filter_by(post_id=post_id, platform_id=platform.id).one_or_none()
    if post_platform is None:
        raise HTTPException(status_code=404, detail="This post isn't on that platform.")
    versions = session.query(PostVersion).filter_by(post_id=post_id, platform_id=platform.id).all()
    return post, platform, post_platform, versions


def _find_version(versions: list[PostVersion], version_number: int) -> PostVersion:
    version = next((v for v in versions if v.version_number == version_number), None)
    if version is None:
        raise HTTPException(status_code=404, detail="Version not found for this post/platform.")
    return version


def _send_back(session, post_id: int, platform_id: int, versions: list[PostVersion], version_number: int) -> None:
    """One version goes back to Drafting (no longer requested or approved); the other versions keep their reviews.
    Its approved snapshot (what the Approved page shows), if any, goes too."""
    for v in versions:
        if v.version_number == version_number:
            v.is_chosen = False
            v.is_approved = False
    session.query(SelectedContent).filter_by(
        post_id=post_id, platform_id=platform_id, version_number=version_number
    ).delete()


def _pending_request(session, post_id: int, platform_id: int, version_number: int) -> ApprovalRequest | None:
    return (
        session.query(ApprovalRequest)
        .filter_by(post_id=post_id, platform_id=platform_id, version_number=version_number, status="pending")
        .order_by(ApprovalRequest.id)
        .first()
    )


def _approved_numbers(versions: list[PostVersion]) -> list[int]:
    return [v.version_number for v in versions if v.is_approved]


def _approve_version(session, post: Post, platform: Platform, version: PostVersion, chosen_by_id: int | None) -> None:
    """The Director's approval: the version is approved and its snapshot is written for the Approved page."""
    version.is_approved = True
    session.query(SelectedContent).filter_by(post_id=post.id, platform_id=platform.id).delete()
    session.flush()
    session.add(
        SelectedContent(
            post_id=post.id,
            topic_id=post.topic_id,
            platform_id=platform.id,
            version_number=version.version_number,
            caption=version.caption,
            hashtags=version.hashtags,
            image_text=version.image_text or "",
            image_brief=version.image_brief,
            image_link=version.image_link,
            chosen_by_id=chosen_by_id,
        )
    )


def _recompute_status(session, post: Post, platform: Platform, versions: list[PostVersion]) -> None:
    """The one place post/platform status is written; the rule itself is app.workflow.derive_status.
    Call after anything that could change it. This session doesn't autoflush, so flush first when the
    change you just made (a new request, a reviewed one) must be seen by the queries here."""
    post_platform = session.query(PostPlatform).filter_by(post_id=post.id, platform_id=platform.id).one()
    requests = (
        session.query(ApprovalRequest)
        .filter_by(post_id=post.id, platform_id=platform.id)
        .order_by(ApprovalRequest.id)
        .all()
    )
    new_status = derive_status(
        posted=post_platform.posted_at is not None,
        scheduled=post_platform.scheduled_for is not None,
        director_approved=any(v.is_approved for v in versions),
        any_chosen=any(v.is_chosen for v in versions),
        requests=[RequestInfo(r.stage, r.status) for r in requests],
    )
    post_platform.status = new_status
    post.status = new_status


def _topic_label(session, post: Post, version_number: int | None = None) -> str:
    """The post as named in notifications; with a version, the way the board names it: "<topic> V2"."""
    topic = session.get(TopicRow, post.topic_id) if post.topic_id else None
    name = topic.topic_name if topic else f"post #{post.id}"
    return f"\"{version_label(name, version_number) if version_number is not None else name}\""


def _users_with_roles(session, roles: tuple[str, ...], exclude: set[int | None]) -> list[int]:
    return [u.id for u in session.query(User).filter(User.role.in_(roles)).all() if u.id not in exclude]


def _notify(session, user_ids, type_: str, message: str, post_id: int) -> None:
    """One in-app notification per distinct user, linking to the post."""
    for user_id in dict.fromkeys(u for u in user_ids if u):
        session.add(Notification(user_id=user_id, type=type_, message=message, link=f"/content/posts/{post_id}"))


@router.post("/posts/{post_id}/choose-version")
def choose_version(
    post_id: int,
    payload: ChooseVersionRequest,
    current_user: CurrentUser = Depends(get_current_user),
) -> dict:
    """Request a version for approval (any signed-in user), or take the request back while it hasn't been submitted.
    Several versions of one post can be requested and reviewed side by side; each goes through review on its own.
    Once a version is submitted, a reviewer has to send it back. For now nothing more can be requested once a
    version of the post is approved (one approved version per post)."""
    with get_session() as session:
        post, platform, post_platform, versions = _load_post_platform(session, post_id, payload.platform)
        version = _find_version(versions, payload.version_number)
        pending = _pending_request(session, post_id, platform.id, version.version_number)
        status = version_status(
            approved=version.is_approved,
            platform_status=post_platform.status,
            chosen=version.is_chosen,
            pending_stage=pending.stage if pending else None,
        )

        if version.is_chosen:
            if status != AWAITING:
                raise HTTPException(
                    status_code=409,
                    detail=f"Version {version.version_number} is in {status}. A reviewer has to send it back first.",
                )
            version.is_chosen = False
            action = "unchoose_version"
        else:
            refusal = another_version_approved(_approved_numbers(versions), version.version_number)
            if refusal:
                raise HTTPException(status_code=409, detail=f"{refusal} Another version can't be requested.")
            if status != DRAFTING:
                raise HTTPException(status_code=409, detail=f"Version {version.version_number} is already in {status}.")
            version.is_chosen = True
            action = "choose_version"
        session.flush()
        _recompute_status(session, post, platform, versions)

        session.add(
            AuditLog(
                user_id=current_user.id,
                action=action,
                entity_type="post",
                entity_id=str(post_id),
                details={"platform": payload.platform, "version_number": payload.version_number},
            )
        )

    return get_post(post_id)


class SubmitForReviewRequest(BaseModel):
    platform: str
    version_number: int


@router.post("/posts/{post_id}/submit-for-review")
def submit_for_review(
    post_id: int, payload: SubmitForReviewRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """Send a requested version to Marketing. Nothing is posted: Marketing reviews it, then the Director. Each
    version is reviewed on its own, so other versions of the post can be in review at the same time."""
    with get_session() as session:
        post, platform, post_platform, versions = _load_post_platform(session, post_id, payload.platform)
        version = _find_version(versions, payload.version_number)
        if not version.is_chosen:
            raise HTTPException(
                status_code=409, detail="Request this version for approval first, then submit it for review."
            )
        pending = _pending_request(session, post_id, platform.id, version.version_number)
        if pending is not None or version.is_approved:
            status = version_status(
                approved=version.is_approved,
                platform_status=post_platform.status,
                chosen=True,
                pending_stage=pending.stage if pending else None,
            )
            raise HTTPException(status_code=409, detail=f"Version {version.version_number} is already in {status}.")
        refusal = another_version_approved(_approved_numbers(versions), version.version_number)
        if refusal:
            raise HTTPException(status_code=409, detail=refusal)

        session.add(
            ApprovalRequest(
                post_id=post_id,
                platform_id=platform.id,
                version_number=version.version_number,
                stage=STAGE_MARKETING,
                requested_by_id=current_user.id,
            )
        )
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="submit_for_review",
                entity_type="post",
                entity_id=str(post_id),
                details={"platform": payload.platform, "version_number": version.version_number},
            )
        )
        session.flush()
        _recompute_status(session, post, platform, versions)

        reviewers = _users_with_roles(session, STAGE_ROLES[STAGE_MARKETING], {current_user.id})
        _notify(
            session,
            reviewers,
            "review_requested",
            f"{current_user.name} submitted {_topic_label(session, post, version.version_number)} ({payload.platform}) "
            "for Marketing review.",
            post_id,
        )

    return get_post(post_id)


@router.get("/approval-requests")
def list_approval_requests(
    status: str = "pending",
    stage: str | None = None,
    current_user: CurrentUser = Depends(require_roles("marketing_head", "director", "admin")),
) -> list[dict]:
    """Review requests. A Marketing Head sees the Marketing stage, a Director the Director stage, an Admin both;
    `stage` narrows it. Each pending row says whether Approve would be refused (another version of
    the post is already approved)."""
    allowed = stages_for_role(current_user.role)
    if stage is not None and stage not in allowed:
        raise HTTPException(status_code=403, detail="You can't see reviews for that stage.")
    with get_session() as session:
        requests = (
            session.query(ApprovalRequest)
            .filter(ApprovalRequest.status == status, ApprovalRequest.stage.in_([stage] if stage else allowed))
            .order_by(ApprovalRequest.requested_at.desc())
            .all()
        )
        out = []
        for req in requests:
            post = session.get(Post, req.post_id)
            topic = session.get(TopicRow, post.topic_id) if post and post.topic_id else None
            platform = session.get(Platform, req.platform_id)
            requester = session.get(User, req.requested_by_id)
            reviewer = session.get(User, req.reviewed_by_id) if req.reviewed_by_id else None
            version = (
                session.query(PostVersion)
                .filter_by(post_id=req.post_id, platform_id=req.platform_id, version_number=req.version_number)
                .one_or_none()
            )
            approved = [
                n
                for (n,) in session.query(PostVersion.version_number).filter_by(
                    post_id=req.post_id, platform_id=req.platform_id, is_approved=True
                )
            ]
            out.append(
                {
                    "id": req.id,
                    "post_id": req.post_id,
                    "stage": req.stage,
                    "topic_name": topic.topic_name if topic else None,
                    "caption": version.caption if version else None,
                    "image_url": f"/content/images/{version.image_link}" if version and version.image_link else None,
                    "platform": platform.name if platform else None,
                    "version_number": req.version_number,
                    "status": req.status,
                    "requested_by": requester.name if requester else "Unknown",
                    "requested_by_email": requester.email if requester else None,
                    "requested_at": req.requested_at.isoformat() if req.requested_at else None,
                    "reviewed_by": reviewer.name if reviewer else None,
                    "reviewed_at": req.reviewed_at.isoformat() if req.reviewed_at else None,
                    "review_note": req.review_note,
                    # Why Approve would be refused (another version of the post is already approved); sending it
                    # back still works.
                    "approve_blocked": (
                        f"{refusal} Send this version back instead."
                        if req.status == "pending" and (refusal := another_version_approved(approved, req.version_number))
                        else None
                    ),
                }
            )
        return out


class RejectApprovalRequest(BaseModel):
    note: str = ""


def _review_context(session, request_id: int, current_user: CurrentUser):
    """The pending request plus its post, platform and versions, after the role check."""
    req = session.get(ApprovalRequest, request_id)
    if req is None:
        raise HTTPException(status_code=404, detail="Approval request not found.")
    if req.status != "pending":
        raise HTTPException(status_code=400, detail=f"This request is already {req.status}.")
    post = session.get(Post, req.post_id)
    platform = session.get(Platform, req.platform_id)
    if post is None or platform is None:
        raise HTTPException(status_code=404, detail="Post not found.")
    refusal = review_refusal(current_user.role, req.stage)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)
    versions = session.query(PostVersion).filter_by(post_id=req.post_id, platform_id=req.platform_id).all()
    return req, post, platform, versions


@router.post("/approval-requests/{request_id}/approve")
def approve_request(
    request_id: int, current_user: CurrentUser = Depends(require_roles("marketing_head", "director", "admin"))
) -> dict:
    """Marketing's approval sends the version on to the Director; the Director's approval makes it ready to post."""
    with get_session() as session:
        req, post, platform, versions = _review_context(session, request_id, current_user)
        version = _find_version(versions, req.version_number)
        if not version.is_chosen:
            raise HTTPException(status_code=409, detail="This version is no longer requested for approval. Reload the page.")
        refusal = another_version_approved(_approved_numbers(versions), req.version_number)
        if refusal:
            raise HTTPException(status_code=409, detail=f"{refusal} Send this version back instead.")

        req.status = "approved"
        req.reviewed_by_id = current_user.id
        req.reviewed_at = datetime.now(timezone.utc)
        label = _topic_label(session, post, req.version_number)
        # Who hears how it goes, unless they approved it themselves.
        people = {post.owner_id, req.requested_by_id} - {current_user.id}

        if req.stage == STAGE_MARKETING:
            session.add(
                ApprovalRequest(
                    post_id=req.post_id,
                    platform_id=req.platform_id,
                    version_number=req.version_number,
                    stage=STAGE_DIRECTOR,
                    requested_by_id=req.requested_by_id,
                )
            )
            reviewers = _users_with_roles(session, STAGE_ROLES[STAGE_DIRECTOR], {current_user.id})
            _notify(
                session,
                reviewers,
                "review_requested",
                f"Marketing approved {label} ({platform.name}). It needs the Director's approval.",
                req.post_id,
            )
            _notify(
                session, people - set(reviewers), "review_progress",
                f"Marketing approved {label}. It is now with the Director.", req.post_id,
            )
            action = "approve_marketing"
        else:
            _approve_version(session, post, platform, version, req.requested_by_id)
            _notify(
                session, people, "review_approved",
                f"The Director approved {label}. It is ready to post.", req.post_id,
            )
            action = "approve_director"

        session.flush()
        _recompute_status(session, post, platform, versions)
        session.add(
            AuditLog(
                user_id=current_user.id,
                action=action,
                entity_type="post",
                entity_id=str(req.post_id),
                details={"request_id": request_id, "platform": platform.name, "version_number": req.version_number},
            )
        )
        post_id = req.post_id

    return get_post(post_id)


@router.post("/approval-requests/{request_id}/reject")
def reject_request(
    request_id: int,
    payload: RejectApprovalRequest,
    current_user: CurrentUser = Depends(require_roles("marketing_head", "director", "admin")),
) -> dict:
    """Send one version back to its creator with a comment; the post's other versions keep their reviews. The creator
    edits it (or requests another version) and submits again."""
    comment = (payload.note or "").strip()
    if not comment:
        raise HTTPException(status_code=400, detail="Add a comment so the creator knows what to change.")
    with get_session() as session:
        req, post, platform, versions = _review_context(session, request_id, current_user)

        req.status = "rejected"
        req.reviewed_by_id = current_user.id
        req.reviewed_at = datetime.now(timezone.utc)
        req.review_note = comment
        _send_back(session, req.post_id, req.platform_id, versions, req.version_number)

        stage_name = "Marketing" if req.stage == STAGE_MARKETING else "the Director"
        _notify(
            session,
            {post.owner_id, req.requested_by_id} - {current_user.id},
            "review_changes_requested",
            f"{stage_name} asked for changes to {_topic_label(session, post, req.version_number)}: {comment}",
            req.post_id,
        )
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="reject_request",
                entity_type="post",
                entity_id=str(req.post_id),
                details={"request_id": request_id, "stage": req.stage, "note": comment},
            )
        )
        session.flush()
        _recompute_status(session, post, platform, versions)
        post_id = req.post_id

    return get_post(post_id)


class ScheduleRequest(BaseModel):
    platform: str
    scheduled_at_ist: str


class PlatformRequest(BaseModel):
    platform: str


class MarkPostedRequest(BaseModel):
    platform: str
    post_url: str | None = None


@router.post("/posts/{post_id}/schedule")
def schedule_post(
    post_id: int, payload: ScheduleRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """Set (or change) the time to post, in IST. Any signed-in user, once the Director has approved the post.
    When the time arrives the app publishes it on LinkedIn by itself if a Marketing Head, Director or Admin scheduled
    it; otherwise it reminds whoever scheduled it and the owner (app/scheduler.py)."""
    with get_session() as session:
        post, platform, post_platform, versions = _load_post_platform(session, post_id, payload.platform)
        if post_platform.status not in POSTABLE_STATUSES:
            raise HTTPException(status_code=409, detail="Only a post the Director has approved can be scheduled.")
        try:
            when = parse_ist_schedule(payload.scheduled_at_ist)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        post_platform.scheduled_for = when
        post_platform.scheduled_by_id = current_user.id
        post_platform.due_notified_at = None
        session.flush()
        _recompute_status(session, post, platform, versions)
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="schedule_post",
                entity_type="post",
                entity_id=str(post_id),
                details={"title": _topic_label(session, post).strip('"'), "platform": payload.platform,
                         "scheduled_for_utc": when.isoformat()},
            )
        )
    return get_post(post_id)


@router.post("/posts/{post_id}/unschedule")
def unschedule_post(
    post_id: int, payload: PlatformRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    with get_session() as session:
        post, platform, post_platform, versions = _load_post_platform(session, post_id, payload.platform)
        if post_platform.status != SCHEDULED:
            raise HTTPException(status_code=409, detail="This post isn't scheduled.")
        post_platform.scheduled_for = None
        post_platform.scheduled_by_id = None
        post_platform.due_notified_at = None
        session.flush()
        _recompute_status(session, post, platform, versions)
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="unschedule_post",
                entity_type="post",
                entity_id=str(post_id),
                details={"title": _topic_label(session, post).strip('"'), "platform": payload.platform},
            )
        )
    return get_post(post_id)


@router.post("/posts/{post_id}/mark-posted")
def mark_posted(
    post_id: int, payload: MarkPostedRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """Someone posted it on LinkedIn by hand and confirms it here (optionally with the link to the post). When the app
    publishes it itself (POST /linkedin/posts/{id}/publish), it records Posted on its own."""
    url = (payload.post_url or "").strip() or None
    if url is not None and not url.lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="The link to the post should start with https://")
    with get_session() as session:
        post, platform, post_platform, versions = _load_post_platform(session, post_id, payload.platform)
        if post_platform.status not in POSTABLE_STATUSES:
            raise HTTPException(status_code=409, detail="Only a post the Director has approved can be marked as posted.")
        post_platform.posted_at = datetime.now(timezone.utc)
        post_platform.posted_by_id = current_user.id
        post_platform.post_url = url
        session.flush()
        _recompute_status(session, post, platform, versions)
        if post.owner_id != current_user.id:
            _notify(
                session,
                [post.owner_id],
                "post_posted",
                f"{current_user.name} posted {_topic_label(session, post)} on {payload.platform}.",
                post_id,
            )
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="mark_posted",
                entity_type="post",
                entity_id=str(post_id),
                details={"title": _topic_label(session, post).strip('"'), "platform": payload.platform,
                         "post_url": url},
            )
        )
    return get_post(post_id)


class RegenerateVersionRequest(BaseModel):
    platform: str
    version_number: int
    # A content angle the person named (the Assistant); without it the Content Agent picks one the post doesn't have.
    angle: str | None = None


@router.post("/posts/{post_id}/regenerate-version")
def regenerate_version(
    post_id: int, payload: RegenerateVersionRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """Writes ONE more version as a new version_number - it never overwrites
    the version it was asked to regenerate. This is the Content agent again
    (same model, same rules, fresh attempt) - not the Edit agent below, which
    takes a free-text change request instead of just trying again."""
    config = load_config()

    with get_session() as session:
        post = session.get(Post, post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="Post not found.")

        platform = session.query(Platform).filter_by(name=payload.platform).one_or_none()
        if platform is None:
            raise HTTPException(status_code=404, detail=f"Platform {payload.platform!r} not found.")

        existing = (
            session.query(PostVersion).filter_by(post_id=post_id, platform_id=platform.id).all()
        )
        source_version = next((v for v in existing if v.version_number == payload.version_number), None)
        if source_version is None:
            raise HTTPException(status_code=404, detail="Version not found for this post/platform.")

        next_number = max(v.version_number for v in existing) + 1
        topic_id = post.topic_id
        platform_id = platform.id
        # Reuse whatever shape this version already had, as long as the app
        # still offers it; a version in a layout that is switched off (or
        # written before `layout` existed) becomes the default - a one-pager.
        source_layout = resolve_layout(source_version.layout or "auto")
        # What the post already says, so the new version is not a near-copy.
        existing_versions = [
            {
                "headline": (v.graphic or {}).get("headline") or "",
                "hook": (validation.sentences(cites.caption_body(v.caption or "")) or [""])[0],
                "angle": v.angle,
            }
            for v in sorted(existing, key=lambda v: v.version_number)
        ]

    try:
        versions, _, _ = _run_content_llm(
            topic_id,
            payload.platform,
            version_count=1,
            config=config,
            layout=source_layout,
            existing_versions=existing_versions,
            post_id=post_id,  # its files from an Assistant chat stay sources
            angle=payload.angle,
        )
    except _ContentGenerationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    v = versions[0]
    progress.step("save", "Saving the new version")
    with get_session() as session:
        version = PostVersion(
            post_id=post_id,
            platform_id=platform_id,
            version_number=next_number,
            caption=v["caption"],
            hashtags=v["hashtags"],
            image_text=v["image_text"],
            post_description=v["post_description"],
            facts_used=v["facts_used"],
            unsupported_snippets=v["unsupported_snippets"],
            grounding_warning=v["grounding_warning"],
            validation_warnings=v["validation_warnings"],
            layout=v.get("layout"),
            graphic=v.get("graphic") or {},
            missing_info=v.get("missing_info") or [],
            visual_direction=v.get("visual_direction") or {},
            source_page_used=v.get("source_page_used") or False,
            source_status=v.get("source_status"),
            angle=v.get("angle"),
        )
        session.add(version)
        _save_citations(session, version, current_user.id, v.get("citation_sources"), v.get("citations"))

        session.add(
            AuditLog(
                user_id=current_user.id,
                action="content_regenerate",
                entity_type="post",
                entity_id=str(post_id),
                details={
                    "platform": payload.platform,
                    "replaced_version": payload.version_number,
                    "new_version": next_number,
                    **({"angle": v.get("angle"), "why": v.get("angle_reason")} if v.get("angle") else {}),
                },
            )
        )

    return get_post(post_id)


@router.delete("/posts/{post_id}/versions/{version_number}")
def delete_version(
    post_id: int,
    version_number: int,
    platform: str,
    current_user: CurrentUser = Depends(get_current_user),
) -> dict:
    """Removes one version a user doesn't like. Always keeps at least one
    version per platform - delete the whole post instead if none should
    remain. If the deleted version was the chosen one, its Approved Content
    snapshot goes with it."""
    with get_session() as session:
        post = session.get(Post, post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="Post not found.")

        platform_row = session.query(Platform).filter_by(name=platform).one_or_none()
        if platform_row is None:
            raise HTTPException(status_code=404, detail=f"Platform {platform!r} not found.")

        versions = (
            session.query(PostVersion).filter_by(post_id=post_id, platform_id=platform_row.id).all()
        )
        target = next((v for v in versions if v.version_number == version_number), None)
        if target is None:
            raise HTTPException(status_code=404, detail="Version not found for this post/platform.")
        if len(versions) <= 1:
            raise HTTPException(
                status_code=400,
                detail="Can't delete the only version for this platform - delete the whole post instead.",
            )
        if target.is_chosen:
            raise HTTPException(
                status_code=409,
                detail="This version is requested for approval or in review. Take back the request (or have a reviewer send it back) before deleting it.",
            )

        session.query(SelectedContent).filter_by(
            post_id=post_id, platform_id=platform_row.id, version_number=version_number
        ).delete()
        session.delete(target)
        session.flush()

        remaining = [v for v in versions if v.version_number != version_number]
        _recompute_status(session, post, platform_row, remaining)

        session.add(
            AuditLog(
                user_id=current_user.id,
                action="content_delete_version",
                entity_type="post_version",
                entity_id=f"{post_id}:{platform}:{version_number}",
                details={"platform": platform, "version_number": version_number},
            )
        )

    return get_post(post_id)


class ImageLayerSpec(BaseModel):
    id: str
    type: str  # "text" | "logo" | "asset" | "panel" | "shape" | "icon"
    x: float
    y: float
    width: float
    height: float
    text: str | None = None
    asset_link: str | None = None
    # "panel" and "shape": which corners are rounded ("tl", "tr", "br", "bl").
    corners: list[str] | None = None
    # A post design's layers (visual_agent/post_design.py, styled_text.py): a text's `style` (styled_text.STYLES) and
    # `size` (fraction of the image height); a text's or shape's `color` ("#263367"); a text's `accent` (the
    # headline's first part, the key points' markers); a panel's or shape's corner `radius` (fraction of the image's
    # shorter side); a shape's or panel's `name` in the Layers list ("Text panel", "Button"); and on the text panel,
    # the image's `design` ("left-indigo-tab"), so the post's next image gets a different one; `shadow` False: a glass
    # panel without its drop shadow (the text panel beside a post's picture, so nothing falls on the picture).
    style: str | None = None
    size: float | None = None
    color: str | None = None
    accent: str | None = None
    radius: float | None = None
    name: str | None = None
    design: str | None = None
    shadow: bool | None = None
    # The one-pager page (visual_agent/one_pager.py): a text's `highlight` (phrases drawn in its accent colour, the
    # product a Title names); a shape's `color_to` (a diagonal fade from `color`), `outline` (a thin line along its
    # inside edge) and `point` ("right": an arrow's pointed side); an "icon" layer's `icon` (its name, for the Layers
    # list) and `paths` (its SVG paths on a 24 x 24 grid, visual_agent/icons.py).
    highlight: list[str] | None = None
    color_to: str | None = None
    outline: str | None = None
    point: str | None = None
    icon: str | None = None
    paths: list[str] | None = None


class EditVersionManualRequest(BaseModel):
    platform: str
    version_number: int
    caption: str | None = None
    hashtags: list[str] | None = None
    image_text: str | None = None
    post_description: str | None = None
    regenerate_image: bool = False
    # Set when the user built the image themselves in the canvas (either
    # tool - AI-brush inpainting or Layers) - when present, that staged file
    # becomes the new version's image as-is, instead of running the Image
    # Prompt + Visual agents again from scratch.
    staged_image_link: str | None = None
    # Set ONLY when staged_image_link came from the Layers tool (not
    # AI-brush) - the same background plus the new layer positions, so the
    # new version STAYS layer-editable. Left unset (the AI-brush case)
    # clears background_image_link/image_layers instead, since that tool
    # necessarily flattens the picture.
    staged_background_image_link: str | None = None
    staged_layers: list[ImageLayerSpec] | None = None


@router.post("/posts/{post_id}/edit-version-manual")
def edit_version_manual(
    post_id: int, payload: EditVersionManualRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """Direct, non-AI edit for small changes: whatever fields are given
    replace the source version's; anything left out is carried over
    unchanged. Always writes a NEW version - the source version is never
    touched. The new version starts with no image unless regenerate_image
    asks the Image Prompt + Visual agents (always gpt-image-2) to make one
    that matches the edited text."""
    with get_session() as session:
        post = session.get(Post, post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="Post not found.")

        platform = session.query(Platform).filter_by(name=payload.platform).one_or_none()
        if platform is None:
            raise HTTPException(status_code=404, detail=f"Platform {payload.platform!r} not found.")

        existing = session.query(PostVersion).filter_by(post_id=post_id, platform_id=platform.id).all()
        source_version = next((v for v in existing if v.version_number == payload.version_number), None)
        if source_version is None:
            raise HTTPException(status_code=404, detail="Version not found for this post/platform.")

        new_caption = payload.caption if payload.caption is not None else source_version.caption
        new_caption = new_caption.strip()
        if not new_caption:
            raise HTTPException(status_code=400, detail="Caption cannot be empty.")

        new_hashtags = (
            validation.normalize_hashtags(payload.hashtags)
            if payload.hashtags is not None
            else source_version.hashtags
        )
        new_image_text = (
            payload.image_text.strip() if payload.image_text is not None else source_version.image_text
        )
        new_post_description = (
            payload.post_description.strip()
            if payload.post_description is not None
            else source_version.post_description
        )

        next_number = max(v.version_number for v in existing) + 1
        # The caption rules a new post is checked with (shown as To check; a manual edit is saved as it is).
        topic_row = session.get(TopicRow, post.topic_id) if post.topic_id else None
        validation_warnings = edit_caption_problems(
            new_caption, layout=source_version.layout, graphic=source_version.graphic or {},
            allowed=f"{topic_row.topic_name if topic_row else ''} {(source_version.graphic or {}).get('headline') or ''}",
            rules=load_rules(session),
        )
        needs_full_regen = payload.regenerate_image and not payload.staged_image_link
        ctx = _post_context(session, post) if needs_full_regen else None
        platform_id = platform.id
        # The Edit paths (manual and AI) only ever change caption/hashtags/
        # image_text - the graphic shape and image-content guidance carry
        # over unchanged from the version being edited.
        source_layout = source_version.layout
        source_graphic = source_version.graphic or {}
        source_missing_info = source_version.missing_info or []
        source_visual_direction = source_version.visual_direction or {}
        source_angle = source_version.angle  # an edit keeps the page, so its page angle too
        used_designs = _designs_in_use(session, post_id) if needs_full_regen else []
        # Where each line is taken from: a line the person left as it was keeps its sources; one they changed or
        # added is marked as edited by hand. A version that had no citations gives none.
        old_cited = _citation_records(session, [source_version.id]).get(source_version.id)
        cited_sources = (old_cited or {}).get("sources")
        cited_lines = (
            cites.carry_over(
                old_cited.get("citations") or [],
                cites.caption_lines(cites.caption_body(new_caption)) + cites.graphic_lines(source_graphic),
            )
            if old_cited
            else None
        )

    image_brief = None
    image_link = None
    background_image_link = None
    image_layers: list = []
    if payload.staged_image_link:
        image_brief = "Edited via the AI canvas (inpainting)."
        image_link = payload.staged_image_link
        if payload.staged_background_image_link and payload.staged_layers is not None:
            # Came from the Layers tool - same background, new positions,
            # so this version STAYS layer-editable.
            background_image_link = payload.staged_background_image_link
            image_layers = [layer.model_dump(exclude_none=True) for layer in payload.staged_layers]
        # Otherwise this came from the AI-brush tool, which operates on the
        # flat composited picture and necessarily re-flattens it - this
        # version is a plain picture again, not layer-editable, same as any
        # version predating this feature (background_image_link/image_layers
        # stay at their None/[] defaults above).
    elif ctx is not None:
        image_brief, background_image_link, image_layers, image_link = _generate_image_for_post(
            industry_name=ctx["industry_name"],
            platform_name=payload.platform,
            topic_name=ctx["topic_name"],
            caption=ctx["caption"] or new_caption,
            short_brief=ctx["short_brief"],
            hashtags=new_hashtags,
            image_text=new_image_text,
            brand_name=ctx["brand_name"],
            brand_file_link=ctx["brand_file_link"],
            other_assets=ctx["other_assets"],
            visual_direction=source_visual_direction,
            graphic=source_graphic,
            used_designs=used_designs,
            layout=source_layout,
        )

    with get_session() as session:
        version = PostVersion(
            post_id=post_id,
            platform_id=platform_id,
            version_number=next_number,
            caption=new_caption,
            hashtags=new_hashtags,
            image_text=new_image_text,
            post_description=new_post_description or "Manually edited version.",
            facts_used=[],
            unsupported_snippets=[],
            grounding_warning=False,
            validation_warnings=validation_warnings,
            image_brief=image_brief,
            image_link=image_link,
            background_image_link=background_image_link,
            image_layers=image_layers,
            layout=source_layout,
            graphic=source_graphic,
            missing_info=source_missing_info,
            visual_direction=source_visual_direction,
            angle=source_angle,
        )
        session.add(version)
        _save_citations(session, version, current_user.id, cited_sources, cited_lines)

        session.add(
            AuditLog(
                user_id=current_user.id,
                action="content_edit_manual",
                entity_type="post",
                entity_id=str(post_id),
                details={
                    "platform": payload.platform,
                    "source_version": payload.version_number,
                    "new_version": next_number,
                    "regenerated_image": payload.regenerate_image,
                },
            )
        )

    return get_post(post_id)


class UpdateVersionHashtagsRequest(BaseModel):
    platform: str
    version_number: int
    hashtags: list[str]


@router.post("/posts/{post_id}/update-version-hashtags")
def update_version_hashtags(
    post_id: int, payload: UpdateVersionHashtagsRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """Replace one version's hashtags IN PLACE (no new version). Hashtags
    don't touch the caption or the image, so the version keeps its picture.
    Refused for a version that is chosen or waiting for approval - those
    must go through "Save as new version" so approved content never
    changes without review."""
    with get_session() as session:
        post = session.get(Post, post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="Post not found.")

        platform = session.query(Platform).filter_by(name=payload.platform).one_or_none()
        if platform is None:
            raise HTTPException(status_code=404, detail=f"Platform {payload.platform!r} not found.")

        version = (
            session.query(PostVersion)
            .filter_by(post_id=post_id, platform_id=platform.id, version_number=payload.version_number)
            .one_or_none()
        )
        if version is None:
            raise HTTPException(status_code=404, detail="Version not found for this post/platform.")
        if version.is_chosen:
            raise HTTPException(
                status_code=409,
                detail="This version is chosen. Save your hashtag changes as a new version instead.",
            )
        pending = (
            session.query(ApprovalRequest)
            .filter_by(
                post_id=post_id,
                platform_id=platform.id,
                version_number=payload.version_number,
                status="pending",
            )
            .first()
        )
        if pending is not None:
            raise HTTPException(
                status_code=409,
                detail="This version is waiting for approval. Save your hashtag changes as a new version instead.",
            )

        old_hashtags = list(version.hashtags or [])
        version.hashtags = validation.normalize_hashtags(payload.hashtags)

        session.add(
            AuditLog(
                user_id=current_user.id,
                action="content_edit_hashtags_in_place",
                entity_type="post",
                entity_id=str(post_id),
                details={
                    "platform": payload.platform,
                    "version": payload.version_number,
                    "old_hashtags": old_hashtags,
                    "new_hashtags": version.hashtags,
                },
            )
        )

    return get_post(post_id)


class EditVersionAIRequest(BaseModel):
    platform: str
    version_number: int
    change_request: str = Field(..., min_length=1)
    regenerate_image: bool = False
    staged_image_link: str | None = None
    staged_background_image_link: str | None = None
    staged_layers: list[ImageLayerSpec] | None = None
    # Change the version itself instead of writing a new one (the Assistant does this when the person chooses it). It
    # keeps the version's image, and it is refused for a version that is chosen, waiting for approval or approved.
    in_place: bool = False
    # Change only this paragraph of the caption (1 = the first line; every block separated by a blank line counts).
    # The other paragraphs, the hashtags and the text on the image stay exactly as they are.
    paragraph: int | None = Field(default=None, ge=1)


def _in_place_refusal(session, post_id: int, platform_id: int, version: PostVersion) -> str | None:
    """Why a version can't be changed in place, or None. A chosen, approved or in-review version changes only through
    a new version, so approved content never changes without review (as update_version_hashtags)."""
    if version.is_approved:
        return "This version is approved."
    if version.is_chosen:
        return "This version is chosen."
    pending = (
        session.query(ApprovalRequest)
        .filter_by(post_id=post_id, platform_id=platform_id, version_number=version.version_number, status="pending")
        .first()
    )
    return "This version is waiting for approval." if pending is not None else None


@router.post("/posts/{post_id}/edit-version-ai")
def edit_version_ai(
    post_id: int, payload: EditVersionAIRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """AI-assisted edit: the Edit agent rewrites the version based on a
    plain-English change request, grounded in the same source material as
    the original - it cannot use the request to smuggle in new facts.
    Writes a NEW version and leaves the source version as it was, unless
    in_place asks to change that version itself (it then keeps its image,
    layout and the text on the image).
    regenerate_image additionally asks the Image Prompt + Visual agents
    (always gpt-image-2) to draw a fresh image matching the edited text."""
    return edit_version(post_id, payload, current_user)


def edit_version(
    post_id: int, payload: EditVersionAIRequest, current_user: CurrentUser, reference_files: list[dict] | None = None,
    on_draft: Callable[[str, bool], None] | None = None,
    on_fixing: Callable[[list[str]], None] | None = None,
) -> dict:
    """edit_version_ai, also for the Assistant (agent/tools/posts.py): `reference_files` ({file_id, name, text}) are
    files from its chat to use as sources too. They stay the post's sources for its later edits and fresh versions
    (save_reference_files). `on_draft(text, done)` gets the new caption while the editor writes it (EditLLM.apply_edit),
    for the chat's live view; `on_fixing(problems)`, the caption rules it broke when it writes it once more."""
    if payload.in_place and (payload.regenerate_image or payload.staged_image_link):
        raise HTTPException(
            status_code=400,
            detail="A change made in the same version keeps its image. Save it as a new version to make a new image.",
        )
    config = load_config()

    with get_session() as session:
        post = session.get(Post, post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="Post not found.")

        platform = session.query(Platform).filter_by(name=payload.platform).one_or_none()
        if platform is None:
            raise HTTPException(status_code=404, detail=f"Platform {payload.platform!r} not found.")

        existing = session.query(PostVersion).filter_by(post_id=post_id, platform_id=platform.id).all()
        source_version = next((v for v in existing if v.version_number == payload.version_number), None)
        if source_version is None:
            raise HTTPException(status_code=404, detail="Version not found for this post/platform.")
        if payload.in_place:
            refusal = _in_place_refusal(session, post_id, platform.id, source_version)
            if refusal:
                raise HTTPException(status_code=409, detail=f"{refusal} Save your changes as a new version instead.")
        source_id = source_version.id

        ctx = _post_context(session, post)
        if payload.paragraph is not None:
            count = len(validation.paragraphs(without_source_link(source_version.caption, ctx["source_link"])))
            if payload.paragraph > count:
                raise HTTPException(
                    status_code=400,
                    detail=f"Version {payload.version_number} has {count} paragraph{'' if count == 1 else 's'} "
                    f"(counted from the first line): there is no paragraph {payload.paragraph}.",
                )
        sources = _citable_sources(
            session, session.get(TopicRow, post.topic_id) if post.topic_id else None, post_id=post_id,
            files=reference_files,
        )
        old_cited = _citation_records(session, [source_version.id]).get(source_version.id)

        current_caption = source_version.caption
        current_hashtags = source_version.hashtags
        current_image_text = source_version.image_text
        next_number = max(v.version_number for v in existing) + 1
        platform_id = platform.id
        # The Edit agent only rewrites caption/hashtags/image_text - the
        # graphic shape and image-content guidance carry over unchanged.
        source_layout = source_version.layout
        source_graphic = source_version.graphic or {}
        source_missing_info = source_version.missing_info or []
        source_visual_direction = source_version.visual_direction or {}
        source_angle = source_version.angle  # an edit keeps the page, so its page angle too
        used_designs = _designs_in_use(session, post_id) if payload.regenerate_image else []
        rules = load_rules(session)

    try:
        result = EditLLM(config.azure).apply_edit(
            topic_name=ctx["topic_name"],
            caption=ctx["caption"] or current_caption,
            short_brief=ctx["short_brief"],
            current_caption=current_caption,
            current_hashtags=current_hashtags,
            current_image_text=current_image_text,
            change_request=payload.change_request,
            source_link=ctx["source_link"],
            sources=sources,
            paragraph=payload.paragraph,
            rules=rules,
            layout=source_layout,
            graphic=source_graphic,
            **({"on_draft": on_draft} if on_draft is not None else {}),
            **({"on_fixing": on_fixing} if on_fixing is not None else {}),
        )
    except EditLLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    image_brief = None
    image_link = None
    background_image_link = None
    image_layers: list = []
    if payload.staged_image_link:
        image_brief = "Edited via the AI canvas (inpainting)."
        image_link = payload.staged_image_link
        if payload.staged_background_image_link and payload.staged_layers is not None:
            background_image_link = payload.staged_background_image_link
            image_layers = [layer.model_dump(exclude_none=True) for layer in payload.staged_layers]
    elif payload.regenerate_image:
        image_brief, background_image_link, image_layers, image_link = _generate_image_for_post(
            industry_name=ctx["industry_name"],
            platform_name=payload.platform,
            topic_name=ctx["topic_name"],
            caption=ctx["caption"] or result["caption"],
            short_brief=ctx["short_brief"],
            hashtags=result["hashtags"],
            image_text=result["image_text"],
            brand_name=ctx["brand_name"],
            brand_file_link=ctx["brand_file_link"],
            other_assets=ctx["other_assets"],
            visual_direction=source_visual_direction,
            graphic=source_graphic,
            used_designs=used_designs,
            layout=source_layout,
        )

    # The Edit agent cites the caption it wrote; the graphic is unchanged, so its lines keep the sources they had
    # (when the edited version had citations and the topic's sources are still the same). After a change to one
    # paragraph, the lines of the paragraphs it kept keep theirs too.
    cited_lines = result.get("citations")
    if cited_lines is not None and old_cited and [_source_key(s) for s in old_cited.get("sources") or []] == [
        _source_key(s) for s in result.get("citation_sources") or []
    ]:
        if result.get("paragraph_text"):
            fresh = {cites.bare(text) for _, _, text in cites.caption_lines(result["paragraph_text"])}
            kept = cites.carry_over(
                [c for c in old_cited.get("citations") or [] if c.get("part") == cites.CAPTION],
                cites.caption_lines(result["caption"]),
            )
            cited_lines = [
                new if cites.bare(new["text"]) in fresh or old["status"] == cites.EDITED else old
                for new, old in zip(cited_lines, kept)
            ]
        cited_lines = cited_lines + cites.carry_over(
            [c for c in old_cited.get("citations") or [] if c.get("part") == cites.GRAPHIC],
            cites.graphic_lines(source_graphic),
        )

    if payload.in_place:
        return _save_edit_in_place(
            post_id, platform_id, source_id, payload, result, cited_lines, current_user, reference_files
        )

    with get_session() as session:
        version = PostVersion(
            post_id=post_id,
            platform_id=platform_id,
            version_number=next_number,
            caption=result["caption"],
            hashtags=result["hashtags"],
            image_text=result["image_text"],
            post_description=result["post_description"],
            facts_used=result["facts_used"],
            unsupported_snippets=result["unsupported_snippets"],
            grounding_warning=result["grounding_warning"],
            validation_warnings=result["validation_warnings"],
            image_brief=image_brief,
            image_link=image_link,
            background_image_link=background_image_link,
            image_layers=image_layers,
            layout=source_layout,
            graphic=source_graphic,
            missing_info=source_missing_info,
            visual_direction=source_visual_direction,
            angle=source_angle,
        )
        session.add(version)
        _save_citations(session, version, current_user.id, result.get("citation_sources"), cited_lines)

        details = {
            "platform": payload.platform,
            "source_version": payload.version_number,
            "new_version": next_number,
            "change_request": payload.change_request,
            "regenerated_image": payload.regenerate_image,
        }
        if payload.paragraph is not None:
            details["paragraph"] = payload.paragraph
        if reference_files:
            details["files"] = [f.get("name") for f in reference_files]
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="content_edit_ai",
                entity_type="post",
                entity_id=str(post_id),
                details=details,
            )
        )
        save_reference_files(session, post_id, reference_files, current_user.id)

    return get_post(post_id)


def _source_key(source: dict) -> str:
    """A source's identity, to tell whether a version's sources are still the same: its link, or for a file (no
    link) its name."""
    return str(source.get("url") or f"{source.get('source')}: {source.get('title')}")


def _save_edit_in_place(post_id: int, platform_id: int, version_id: int, payload: EditVersionAIRequest, result: dict,
                        cited_lines: list | None, current_user: CurrentUser,
                        reference_files: list[dict] | None = None) -> dict:
    """Writes the Edit agent's text into the version it edited (edit_version_ai with in_place). The image, layout, the
    text on the image (graphic) and the image guidance stay: the edit doesn't change what the image shows. The
    version's citations get a new record (the latest one counts)."""
    with get_session() as session:
        version = session.get(PostVersion, version_id)
        if version is None:
            raise HTTPException(status_code=404, detail="Version not found for this post/platform.")
        # It may have been chosen or sent for approval while the Edit agent was writing.
        refusal = _in_place_refusal(session, post_id, platform_id, version)
        if refusal:
            raise HTTPException(status_code=409, detail=f"{refusal} Save your changes as a new version instead.")
        version.caption = result["caption"]
        version.hashtags = result["hashtags"]
        version.image_text = result["image_text"]
        version.post_description = result["post_description"]
        version.facts_used = result["facts_used"]
        version.unsupported_snippets = result["unsupported_snippets"]
        version.grounding_warning = result["grounding_warning"]
        version.validation_warnings = result["validation_warnings"]
        _save_citations(session, version, current_user.id, result.get("citation_sources"), cited_lines)
        details = {
            "platform": payload.platform,
            "source_version": payload.version_number,
            "in_place": True,
            "change_request": payload.change_request,
            "regenerated_image": False,
        }
        if payload.paragraph is not None:
            details["paragraph"] = payload.paragraph
        if reference_files:
            details["files"] = [f.get("name") for f in reference_files]
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="content_edit_ai",
                entity_type="post",
                entity_id=str(post_id),
                details=details,
            )
        )
        save_reference_files(session, post_id, reference_files, current_user.id)
    return get_post(post_id)


class GenerateImageRequest(BaseModel):
    platform: str
    version_number: int


@router.post("/posts/{post_id}/generate-image")
def generate_image(
    post_id: int, payload: GenerateImageRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """Image Prompt agent writes a brief from this version's image_text,
    then the Visual agent turns that brief into an actual PNG. Both are a
    real Foundry resource call, not a placeholder - this fails with a clear
    error if that resource/deployment isn't configured, rather than faking
    an image."""
    with get_session() as session:
        post = session.get(Post, post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="Post not found.")

        platform = session.query(Platform).filter_by(name=payload.platform).one_or_none()
        if platform is None:
            raise HTTPException(status_code=404, detail=f"Platform {payload.platform!r} not found.")

        version = (
            session.query(PostVersion)
            .filter_by(post_id=post_id, platform_id=platform.id, version_number=payload.version_number)
            .one_or_none()
        )
        if version is None:
            raise HTTPException(status_code=404, detail="Version not found for this post/platform.")

        ctx = _post_context(session, post)
        hashtags = version.hashtags
        image_text = version.image_text
        version_caption = version.caption
        version_visual_direction = version.visual_direction or {}
        version_graphic = version.graphic or {}
        version_layout = version.layout
        # The post's designs, this version's own included: a new image of it looks different.
        used_designs = _designs_in_use(session, post_id)
        version_id = version.id
        version_number = version.version_number
        platform_id = platform.id
        post_industry_id = post.industry_id

    with get_session() as session:
        job = Job(job_type="visual", industry_id=post_industry_id, status="running")
        session.add(job)
        session.flush()
        job_id = job.id

    try:
        brief, background_image_link, image_layers, relative_path = _generate_image_for_post(
            industry_name=ctx["industry_name"],
            platform_name=payload.platform,
            topic_name=ctx["topic_name"],
            caption=ctx["caption"] or version_caption,
            short_brief=ctx["short_brief"],
            hashtags=hashtags,
            image_text=image_text,
            brand_name=ctx["brand_name"],
            brand_file_link=ctx["brand_file_link"],
            other_assets=ctx["other_assets"],
            visual_direction=version_visual_direction,
            graphic=version_graphic,
            used_designs=used_designs,
            layout=version_layout,
        )
    except HTTPException:
        with get_session() as session:
            job = session.get(Job, job_id)
            job.status = "failed"
            job.updated_at = datetime.now(tz=timezone.utc)
        raise

    with get_session() as session:
        version = session.get(PostVersion, version_id)
        version.image_brief = brief
        version.image_link = relative_path
        version.background_image_link = background_image_link
        version.image_layers = image_layers

        job = session.get(Job, job_id)
        job.status = "succeeded"
        job.updated_at = datetime.now(tz=timezone.utc)

        # Keep the durable "selected content" snapshot in sync if this
        # version is the one currently chosen for this post/platform.
        selected = (
            session.query(SelectedContent)
            .filter_by(post_id=post_id, platform_id=platform_id, version_number=version_number)
            .one_or_none()
        )
        if selected is not None:
            selected.image_brief = brief
            selected.image_link = relative_path

        session.add(
            AuditLog(
                user_id=current_user.id,
                action="generate_image",
                entity_type="post_version",
                entity_id=f"{post_id}:{payload.platform}:{payload.version_number}",
                details={"platform": payload.platform, "version_number": payload.version_number},
            )
        )

    return get_post(post_id)


class RenderLayersRequest(BaseModel):
    background_image_link: str
    layers: list[ImageLayerSpec]


@router.post("/posts/{post_id}/render-layers")
def render_layers_endpoint(
    post_id: int, payload: RenderLayersRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """Pure, deterministic re-composite of `layers` onto `background_image_link`
    - no AI call, same staging contract as /inpaint-image (no PostVersion
    write, just a new saved file handed back for the canvas to chain further
    edits or for the caller to attach via `staged_image_link`). This is what
    makes moving/resizing/deleting/reordering a layer instant and free.
    """
    with get_session() as session:
        post = session.get(Post, post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="Post not found.")

    source_path = resolve_generated_image_path(payload.background_image_link)
    if not source_path.exists():
        raise HTTPException(status_code=404, detail="Background image not found.")
    background_bytes = source_path.read_bytes()

    # Use the brand's own uploaded font, if any, the same way image
    # generation does - otherwise render_layers falls back to the bundled
    # default font.
    font_path = None
    with get_session() as session:
        font_asset = session.query(Asset).filter_by(asset_type="font").order_by(Asset.id).first()
        if font_asset is not None:
            font_path = resolve_asset_path(font_asset.file_link)

    layer_dicts = [layer.model_dump(exclude_none=True) for layer in payload.layers]
    try:
        composite_bytes = render_layers(background_bytes, layer_dicts, resolve_asset_path, font_path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not render layers: {exc}") from exc

    relative_path = save_generated_image(composite_bytes)

    with get_session() as session:
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="render_layers",
                entity_type="post",
                entity_id=str(post_id),
                details={"background_image_link": payload.background_image_link, "layer_count": len(layer_dicts)},
            )
        )

    return {"image_link": relative_path, "image_url": f"/content/images/{relative_path}"}


class InpaintImageRequest(BaseModel):
    image_link: str
    prompt: str = Field(..., min_length=1)
    # A "data:image/png;base64,...." string from the canvas: opaque pixels
    # mark the SELECTED region (this app's own convention everywhere else -
    # both modes below take it in this polarity and convert as needed).
    mask_data_url: str
    # The version's own image_brief (its established color palette/style/
    # mood, written when it was first generated) - passed through so the
    # Edit Prompt agent can match it instead of guessing a style from
    # scratch. Only used by "sticker" mode. None for an image predating this
    # field, or if the frontend has no brief for the current image at hand.
    image_brief: str | None = None
    # "fill": a real images.edit call that sees the original image and
    # blends a change into the selection in place (may return several
    # variations to choose from). "sticker": generate a standalone
    # transparent-background object/asset and paste it (the earlier,
    # still-available approach - can only add, not blend-edit in place).
    mode: Literal["fill", "sticker"] = "fill"
    # Fill mode only: how many variations to generate (clamped server-side
    # to VisualConfig.fill_n_max). Ignored for sticker mode (always 1).
    n: int | None = None


@router.post("/posts/{post_id}/inpaint-image")
def inpaint_image(
    post_id: int, payload: InpaintImageRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """Canvas-driven image edit - the image side of the Edit Agent (see
    visual_agent.edit_agent.ImageEditAgent; the text side is
    content_agent.edit_client.EditLLM, used by edit-version-ai below). The
    user brushes/selects part of an existing generated image and types what
    should happen there. Does NOT touch any PostVersion row - it just saves
    new file(s) (same as any other generated image) and hands their paths
    back, so the canvas can keep chaining edits before the caller decides to
    attach one to a real version via edit-version-manual/edit-version-ai's
    `staged_image_link`.

    Response shape is the same for both modes: `{"mode", "variations": [...]}`
    - sticker mode (and the asset-paste shortcut within it) always returns
    exactly one variation; fill mode may return several for the user to
    choose between.
    """
    with get_session() as session:
        post = session.get(Post, post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="Post not found.")
        candidate_assets = _pasteable_assets(session)

    source_path = resolve_generated_image_path(payload.image_link)
    if not source_path.exists():
        raise HTTPException(status_code=404, detail="Source image not found.")
    original_bytes = source_path.read_bytes()

    header, _, encoded = payload.mask_data_url.partition(",")
    if not encoded or "base64" not in header:
        raise HTTPException(status_code=400, detail="mask_data_url must be a base64 data URL.")
    try:
        mask_bytes = base64.b64decode(encoded)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=f"Could not decode mask_data_url: {exc}") from exc

    visual_config = load_visual_config()
    agent = ImageEditAgent(text_config=load_image_prompt_config().azure, visual_config=visual_config)

    if payload.mode == "fill":
        n = payload.n if payload.n is not None else visual_config.fill_n_default
        try:
            variation_bytes_list = agent.fill_region(
                original_bytes=original_bytes,
                selection_mask_bytes=mask_bytes,
                prompt=payload.prompt,
                n=n,
            )
        except ImageEditAgentError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        variation_links = [save_generated_image(b) for b in variation_bytes_list]
        details = {
            "source_image_link": payload.image_link,
            "prompt": payload.prompt,
            "mode": "fill",
            "variation_count": len(variation_links),
        }
        with get_session() as session:
            session.add(
                AuditLog(
                    user_id=current_user.id,
                    action="inpaint_image_fill",
                    entity_type="post",
                    entity_id=str(post_id),
                    details=details,
                )
            )
        return {
            "mode": "fill",
            "variations": [{"image_link": link, "image_url": f"/content/images/{link}"} for link in variation_links],
        }

    # mode == "sticker"
    image_brief = payload.image_brief
    if image_brief is None:
        with get_session() as session:
            image_brief = _lookup_image_brief(session, post_id)
    if image_brief is None:
        try:
            image_brief = EditPromptLLM(load_image_prompt_config().azure).describe_image_style(original_bytes)
        except EditPromptError:
            logger.exception("Vision style-description fallback failed; proceeding without an image_brief")
            image_brief = None

    try:
        final_bytes, edit_details = agent.edit_region(
            original_bytes=original_bytes,
            mask_bytes=mask_bytes,
            prompt=payload.prompt,
            image_brief=image_brief,
            candidate_assets=candidate_assets,
        )
    except ImageEditAgentError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    action = "inpaint_image_asset_paste" if edit_details.get("mechanism") == "asset_paste" else "inpaint_image"
    details = {"source_image_link": payload.image_link, "prompt": payload.prompt, "mode": "sticker", **edit_details}

    relative_path = save_generated_image(final_bytes)
    with get_session() as session:
        session.add(
            AuditLog(
                user_id=current_user.id,
                action=action,
                entity_type="post",
                entity_id=str(post_id),
                details=details,
            )
        )

    return {
        "mode": "sticker",
        "variations": [{"image_link": relative_path, "image_url": f"/content/images/{relative_path}"}],
    }


@router.get("/images/{filename}")
def get_generated_image(filename: str) -> FileResponse:
    path = resolve_generated_image_path(filename)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Image not found.")
    # Every image gets a new file name (save_generated_image), so a browser can keep it: a changed image is a new address.
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=31536000, immutable"})


@router.get("/selected")
def list_selected_content(industry: str | None = None) -> list[dict]:
    """Posts the Director approved, with what was approved (caption, image) and where they are now:
    Ready to post, Scheduled or Posted. Decoupled from the live Post/PostVersion rows."""
    chooser, scheduler = aliased(User), aliased(User)
    with get_session() as session:
        # Read together, not post by post: the database is remote (about a quarter of a second a query).
        query = (
            session.query(SelectedContent, PostPlatform, TopicRow.topic_name, Platform.name, chooser.name, scheduler.name)
            .join(Post, SelectedContent.post_id == Post.id)
            .outerjoin(TopicRow, TopicRow.id == SelectedContent.topic_id)
            .outerjoin(Platform, Platform.id == SelectedContent.platform_id)
            .outerjoin(chooser, chooser.id == SelectedContent.chosen_by_id)
            .join(
                PostPlatform,
                and_(
                    PostPlatform.post_id == SelectedContent.post_id,
                    PostPlatform.platform_id == SelectedContent.platform_id,
                ),
            )
            .join(
                PostVersion,
                and_(
                    PostVersion.post_id == SelectedContent.post_id,
                    PostVersion.platform_id == SelectedContent.platform_id,
                    PostVersion.version_number == SelectedContent.version_number,
                ),
            )
            .outerjoin(scheduler, scheduler.id == PostPlatform.scheduled_by_id)
            .filter(PostPlatform.status.in_((*POSTABLE_STATUSES, POSTED)), PostVersion.is_approved.is_(True))
        )
        if industry:
            query = query.join(Industry, Industry.id == Post.industry_id).filter(Industry.name == industry)

        out = []
        linkedin_set_up = linkedin.linkedin_settings() is not None
        rows = query.order_by(SelectedContent.chosen_at.desc()).all()
        attempts: dict[int, PostAttempt] = {}  # the latest try of each: the last one read wins
        if rows:
            tries = session.query(PostAttempt).filter(PostAttempt.post_platform_id.in_({pp.id for _, pp, *_ in rows}))
            for attempt in tries.order_by(PostAttempt.id):
                attempts[attempt.post_platform_id] = attempt
        for row, pp, topic_name, platform_name, chosen_by, scheduled_by in rows:
            attempt = attempts.get(pp.id)
            out.append(
                {
                    "id": row.id,
                    "post_id": row.post_id,
                    "topic_id": row.topic_id,
                    "topic_name": topic_name,
                    "platform": platform_name,
                    "version_number": row.version_number,
                    "status": pp.status,
                    "scheduled_for": pp.scheduled_for.isoformat() if pp.scheduled_for else None,
                    "scheduled_by": scheduled_by,
                    # At its scheduled time the app publishes it by itself (LinkedIn is set up); otherwise the
                    # time only brings a reminder.
                    "auto_publish": bool(
                        pp.status == SCHEDULED
                        and platform_name == "LinkedIn"
                        and scheduled_by is not None
                        and linkedin_set_up
                    ),
                    "posted_at": pp.posted_at.isoformat() if pp.posted_at else None,
                    "post_url": pp.post_url,
                    # Remove from LinkedIn can delete it there too (the app knows its ID); otherwise it was posted
                    # by hand and only moves back to Ready to post.
                    "removable_on_linkedin": (
                        pp.posted_at is not None and linkedin.deletable_urn(pp.platform_post_id, pp.post_url) is not None
                    ),
                    "caption": row.caption,
                    "hashtags": row.hashtags,
                    "image_text": row.image_text,
                    "image_brief": row.image_brief,
                    "image_url": f"/content/images/{row.image_link}" if row.image_link else None,
                    "chosen_by": chosen_by,
                    "chosen_at": row.chosen_at.isoformat() if row.chosen_at else None,
                    # The app's latest try at publishing it on LinkedIn: Sending | Posted | Rejected | Unknown.
                    "publish_attempt": (
                        {
                            "state": attempt_state(attempt.state, attempt.attempted_at),
                            "at": attempt.attempted_at.isoformat() if attempt.attempted_at else None,
                        }
                        if attempt
                        else None
                    ),
                }
            )
        return out
