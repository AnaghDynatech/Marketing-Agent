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
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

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
    PostPlatform,
    PostVersion,
    SelectedContent,
    SourceItem,
    User,
    VideoTranscript,
)
from app.db.models import Topic as TopicRow
from app.db.session import get_session
from app.storage import resolve_asset_path, resolve_generated_image_path, save_generated_image
from content_agent import validation
from content_agent.config import MAX_VERSIONS_PER_POST, MIN_VERSIONS_PER_POST, load_config
from content_agent.edit_client import EditLLM, EditLLMError
from content_agent.llm_client import LAYOUTS, LAYOUT_LABELS, ContentLLM, ContentLLMError
from visual_agent.compositor import RASTER_EXTENSIONS, default_layers_for, render_layers
from visual_agent.config import load_image_prompt_config, load_visual_config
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
        "layouts": list(LAYOUTS),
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
        if value not in ("auto", *LAYOUTS):
            raise ValueError(f"layout must be 'auto' or one of {list(LAYOUTS)}")
        return value


def _version_dict(v: PostVersion, pending_versions: set[int] = frozenset()) -> dict:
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
        "pending_approval": v.version_number in pending_versions,
        "layout": v.layout,
        "graphic": v.graphic,
        "missing_info": v.missing_info,
        "visual_direction": v.visual_direction,
        "source_page_used": v.source_page_used,
        "source_status": v.source_status,
    }


def _lookup_grounding(session, source_link: str | None) -> tuple[str | None, str | None]:
    """Extra real source material beyond the topic's own caption/short_brief,
    when it was actually persisted: a source item's title, and - for a
    video - its transcript excerpt. Returns (source_title, transcript_excerpt),
    either side None if nothing matches."""
    if not source_link:
        return None, None

    source_title = None
    item = session.query(SourceItem).filter_by(url=source_link).one_or_none()
    if item is not None:
        source_title = item.title

    transcript_excerpt = None
    video = session.query(VideoTranscript).filter_by(video_url=source_link).one_or_none()
    if video is not None and video.has_transcript and video.transcript_text:
        transcript_excerpt = video.transcript_text[:_TRANSCRIPT_EXCERPT_CHARS]

    return source_title, transcript_excerpt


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
    source_title, transcript_excerpt = _lookup_grounding(session, source_link)
    return {
        "topic_name": topic.topic_name if topic else "(own topic, no linked research topic)",
        "caption": topic.caption if topic else "",
        "short_brief": topic.short_brief if topic else "",
        "source_link": source_link,
        "source_title": source_title,
        "transcript_excerpt": transcript_excerpt,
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
    actually present in that post's own topic/caption/hashtags/image text."""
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
) -> tuple[str, str, list[dict], str]:
    """Runs Image Prompt -> Visual Agent (always gpt-image-2, per its own
    config) to get a CLEAN background (no text/logo/assets baked in - the
    brief now explicitly reserves that space, see image_prompt_client.py),
    then draws the headline text and places the logo/brand-asset badges
    itself as real, independently editable layers (visual_agent.compositor.
    render_layers) instead of baking them into the AI's output. Returns
    (image_brief, background_image_link, image_layers, image_link) - the
    first two plus image_layers are what later let the canvas's Layers tab
    move/resize/delete/reorder any of them for free, with no further AI
    call. Raises HTTPException(502) on a real model/service failure, same
    shape every image-generating endpoint already surfaces.

    other_assets' file bytes are NEVER sent to either model - only each
    asset's name/type/description (plain text) goes into the Image Prompt
    call, so the brief can reserve space for one if it's relevant. Whichever
    asset actually ends up relevant is pasted onto the final PNG by plain
    Pillow code (render_layers), identically to the brand logo - no model
    ever touches its pixels. An asset_type == "font" entry is used as the
    brand's own typeface instead of the bundled default, if one was uploaded.

    visual_direction (the Content Agent's own call on what the image should
    contain) is passed straight through to the Image Prompt agent, which
    follows it instead of guessing its own scene/callout from scratch."""
    try:
        brief = ImagePromptLLM(load_image_prompt_config().azure).write_brief(
            industry=industry_name,
            platform=platform_name,
            topic_name=topic_name,
            caption=caption,
            short_brief=short_brief,
            hashtags=hashtags,
            image_text=image_text,
            brand_name=brand_name,
            available_assets=other_assets,
            visual_direction=visual_direction,
        )
        background_bytes = VisualAgent(load_visual_config()).generate_image(brief)
    except (ImagePromptError, VisualAgentError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    topic_text = " ".join(filter(None, [topic_name, caption, short_brief, image_text, " ".join(hashtags or [])]))
    relevant_asset_links = []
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
        relevant_asset_links.append(asset["file_link"])

    layers = default_layers_for(
        image_text=image_text, brand_file_link=brand_file_link, other_asset_links=relevant_asset_links
    )
    try:
        composite_bytes = render_layers(background_bytes, layers, resolve_asset_path, font_path)
    except Exception:
        logger.exception("Layer rendering failed; using the clean background without text/logo")
        composite_bytes = background_bytes

    background_image_link = save_generated_image(background_bytes)
    image_link = save_generated_image(composite_bytes)
    return brief, background_image_link, layers, image_link


@router.post("/generate")
def generate_content(
    payload: GenerateContentRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    config = load_config()
    version_count = payload.version_count or config.versions_per_post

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
) -> tuple[list[dict], int, int]:
    """Looks up the topic/platform and calls the LLM. No DB writes beyond the
    lookup - callers decide what to persist (a brand-new post, or one
    appended version for Regenerate)."""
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
        topic_source_link = topic.source_link
        topic_source_type = topic.source_type
        source_title, transcript_excerpt = _lookup_grounding(session, topic_source_link)
        industry_id = topic.industry_id
        industry_name = industry.name if industry else "unknown"
        tone_rules = platform.tone_rules
        platform_id = platform.id

    try:
        llm = ContentLLM(config.azure)
        versions = llm.generate_versions(
            industry=industry_name,
            platform=platform_name,
            topic_name=topic_name,
            caption=topic_caption,
            short_brief=topic_brief,
            source_link=topic_source_link,
            source_title=source_title,
            transcript_excerpt=transcript_excerpt,
            tone_rules=tone_rules,
            # No voice-guide asset upload/reader exists yet - wire this up
            # once that's built; the prompt handles its absence gracefully.
            voice_guide=None,
            version_count=version_count,
            layout=layout,
            source_type=topic_source_type,
        )
    except ContentLLMError as exc:
        raise _ContentGenerationError(f"content generation failed: {exc}") from exc

    return versions, industry_id, platform_id


def _generate_for_topic(
    topic_id: int,
    platform_name: str,
    version_count: int,
    config,
    current_user: CurrentUser,
    layout: str = "auto",
) -> dict:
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
            topic_id, platform_name, version_count, config, layout=layout
        )
    except _ContentGenerationError:
        with get_session() as session:
            job = session.get(Job, job_id)
            job.status = "failed"
            job.updated_at = datetime.now(tz=timezone.utc)
        raise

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
            session.add(
                PostVersion(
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
                )
            )

        job = session.get(Job, job_id)
        job.status = "succeeded"
        job.updated_at = datetime.now(tz=timezone.utc)
        job.post_id = post.id

        session.add(
            AuditLog(
                user_id=current_user.id,
                action="content_generate",
                entity_type="post",
                entity_id=str(post.id),
                details={"topic_id": topic_id, "platform": platform_name, "version_count": len(versions)},
            )
        )
        session.flush()
        post_id = post.id

    return {
        "post_id": post_id,
        "platform": platform_name,
        "versions": versions,
    }


@router.get("/posts")
def list_posts(topic_id: int | None = None, industry: str | None = None) -> list[dict]:
    with get_session() as session:
        query = session.query(Post)
        if topic_id is not None:
            query = query.filter(Post.topic_id == topic_id)
        if industry:
            industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
            if industry_row is None:
                return []
            query = query.filter(Post.industry_id == industry_row.id)

        posts = query.order_by(Post.created_at.desc()).all()
        out = []
        for post in posts:
            topic = session.get(TopicRow, post.topic_id) if post.topic_id else None
            platforms = session.query(PostPlatform).filter_by(post_id=post.id).all()
            out.append(
                {
                    "id": post.id,
                    "topic_id": post.topic_id,
                    "topic_name": topic.topic_name if topic else None,
                    "status": post.status,
                    "created_at": post.created_at.isoformat() if post.created_at else None,
                    "platforms": [
                        {
                            "platform": session.get(Platform, pp.platform_id).name,
                            "status": pp.status,
                        }
                        for pp in platforms
                    ],
                }
            )
        return out


@router.get("/posts/{post_id}")
def get_post(post_id: int) -> dict:
    with get_session() as session:
        post = session.get(Post, post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="Post not found.")

        topic = session.get(TopicRow, post.topic_id) if post.topic_id else None
        post_platforms = session.query(PostPlatform).filter_by(post_id=post.id).all()

        platforms_out = []
        for pp in post_platforms:
            platform = session.get(Platform, pp.platform_id)
            versions = (
                session.query(PostVersion)
                .filter_by(post_id=post.id, platform_id=pp.platform_id)
                .order_by(PostVersion.version_number)
                .all()
            )
            pending_versions = {
                r.version_number
                for r in session.query(ApprovalRequest).filter_by(
                    post_id=post.id, platform_id=pp.platform_id, status="pending"
                )
            }
            platforms_out.append(
                {
                    "platform": platform.name,
                    "status": pp.status,
                    "versions": [_version_dict(v, pending_versions) for v in versions],
                }
            )

        return {
            "id": post.id,
            "topic_id": post.topic_id,
            "topic_name": topic.topic_name if topic else None,
            "topic_caption": topic.caption if topic else None,
            "status": post.status,
            "created_at": post.created_at.isoformat() if post.created_at else None,
            "platforms": platforms_out,
        }


@router.delete("/posts/{post_id}", status_code=204)
def delete_post(post_id: int, current_user: CurrentUser = Depends(get_current_user)) -> None:
    """Deletes a post and everything generated for it (all platforms, all
    versions). The audit trail is kept, not deleted, as a record of what
    happened - only the content itself goes away."""
    with get_session() as session:
        post = session.get(Post, post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="Post not found.")

        topic_id = post.topic_id
        session.query(SelectedContent).filter_by(post_id=post_id).delete()
        session.query(PostVersion).filter_by(post_id=post_id).delete()
        session.query(PostPlatform).filter_by(post_id=post_id).delete()
        session.query(Job).filter_by(post_id=post_id).delete()

        session.add(
            AuditLog(
                user_id=current_user.id,
                action="content_delete",
                entity_type="post",
                entity_id=str(post_id),
                details={"topic_id": topic_id},
            )
        )
        session.delete(post)


class ChooseVersionRequest(BaseModel):
    platform: str
    version_number: int


def _set_chosen(
    session,
    post: Post,
    platform: Platform,
    versions: list[PostVersion],
    chosen_version: PostVersion,
    current_user: CurrentUser,
    chosen: bool,
) -> None:
    """What choosing/un-choosing a version actually does: flip the flags,
    upsert/delete its SelectedContent snapshot (what Approved Content reads
    from), recompute the post/platform's status. Shared by the direct
    choose_version endpoint (the marketing_head/admin revoke path) and
    approve_request below (the only way a plain `user`'s pick takes
    effect) - one definition of "chosen" for both."""
    chosen_version.is_chosen = chosen
    chosen_version.is_approved = chosen

    existing_selected = (
        session.query(SelectedContent)
        .filter_by(post_id=post.id, platform_id=platform.id, version_number=chosen_version.version_number)
        .one_or_none()
    )
    if chosen:
        if existing_selected is not None:
            session.delete(existing_selected)
            session.flush()
        session.add(
            SelectedContent(
                post_id=post.id,
                topic_id=post.topic_id,
                platform_id=platform.id,
                version_number=chosen_version.version_number,
                caption=chosen_version.caption,
                hashtags=chosen_version.hashtags,
                image_text=chosen_version.image_text,
                image_brief=chosen_version.image_brief,
                image_link=chosen_version.image_link,
                chosen_by_id=current_user.id,
            )
        )
    elif existing_selected is not None:
        session.delete(existing_selected)

    _recompute_status(session, post, platform, versions)


def _recompute_status(session, post: Post, platform: Platform, versions: list[PostVersion]) -> None:
    """The one place post/platform status is decided: Approved once any
    version is chosen; Awaiting approval only while a request is genuinely
    pending marketing_head/admin review (not just "freshly generated");
    Drafting otherwise. Called after anything that could change either of
    those - choosing/un-choosing, filing a request, or rejecting one."""
    any_chosen = any(v.is_chosen for v in versions)
    if any_chosen:
        new_status = "Approved"
    else:
        has_pending = (
            session.query(ApprovalRequest)
            .filter_by(post_id=post.id, platform_id=platform.id, status="pending")
            .first()
            is not None
        )
        new_status = "Awaiting approval" if has_pending else "Drafting"

    post_platform = session.query(PostPlatform).filter_by(post_id=post.id, platform_id=platform.id).one()
    post_platform.status = new_status
    post.status = new_status


@router.post("/posts/{post_id}/choose-version")
def choose_version(
    post_id: int,
    payload: ChooseVersionRequest,
    current_user: CurrentUser = Depends(require_roles("marketing_head", "admin")),
) -> dict:
    """Direct choose/un-choose, restricted to marketing_head/admin. For a
    plain `user` this is unreachable - see request_approval below, which is
    what "Choose this version" now calls for everyone. A reviewer uses this
    endpoint mainly to revoke (un-choose) an already-approved version."""
    with get_session() as session:
        post = session.get(Post, post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="Post not found.")

        platform = session.query(Platform).filter_by(name=payload.platform).one_or_none()
        if platform is None:
            raise HTTPException(status_code=404, detail=f"Platform {payload.platform!r} not found.")

        versions = (
            session.query(PostVersion).filter_by(post_id=post_id, platform_id=platform.id).all()
        )
        chosen = next((v for v in versions if v.version_number == payload.version_number), None)
        if chosen is None:
            raise HTTPException(status_code=404, detail="Version not found for this post/platform.")

        # Toggle - a post can have more than one of its versions approved at
        # once, so choosing one never un-chooses the others. Clicking an
        # already-chosen version un-chooses just that one.
        now_chosen = not chosen.is_chosen
        _set_chosen(session, post, platform, versions, chosen, current_user, now_chosen)

        session.add(
            AuditLog(
                user_id=current_user.id,
                action="choose_version" if now_chosen else "unchoose_version",
                entity_type="post",
                entity_id=str(post_id),
                details={"platform": payload.platform, "version_number": payload.version_number},
            )
        )

    return get_post(post_id)


class RequestApprovalRequest(BaseModel):
    platform: str
    version_number: int


@router.post("/posts/{post_id}/request-approval")
def request_approval(
    post_id: int, payload: RequestApprovalRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """What "Choose this version" calls for every user, including
    marketing_head/admin - one consistent, audited path. Creates a pending
    ApprovalRequest; nothing about the version itself changes until a
    marketing_head/admin reviewer approves it from the Approvals page
    (approve_request below)."""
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

        existing_pending = (
            session.query(ApprovalRequest)
            .filter_by(
                post_id=post_id,
                platform_id=platform.id,
                version_number=payload.version_number,
                status="pending",
            )
            .one_or_none()
        )
        if existing_pending is not None:
            raise HTTPException(status_code=400, detail="This version already has a pending approval request.")

        session.add(
            ApprovalRequest(
                post_id=post_id,
                platform_id=platform.id,
                version_number=payload.version_number,
                requested_by_id=current_user.id,
            )
        )
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="request_approval",
                entity_type="post",
                entity_id=str(post_id),
                details={"platform": payload.platform, "version_number": payload.version_number},
            )
        )
        # This session doesn't autoflush - without this, _recompute_status's
        # own query below wouldn't see the pending request just added above.
        session.flush()

        all_versions = (
            session.query(PostVersion).filter_by(post_id=post_id, platform_id=platform.id).all()
        )
        _recompute_status(session, post, platform, all_versions)

        topic = session.get(TopicRow, post.topic_id) if post.topic_id else None
        topic_label = topic.topic_name if topic else f"post #{post_id}"
        message = (
            f"{current_user.name} requested approval for \"{topic_label}\" "
            f"({payload.platform}, version {payload.version_number})."
        )
        reviewers = session.query(User).filter(User.role.in_(("marketing_head", "admin"))).all()
        for reviewer in reviewers:
            session.add(
                Notification(
                    user_id=reviewer.id,
                    type="approval_request",
                    message=message,
                    link=f"/content/posts/{post_id}",
                )
            )

    return get_post(post_id)


@router.get("/approval-requests")
def list_approval_requests(
    status: str = "pending",
    current_user: CurrentUser = Depends(require_roles("marketing_head", "admin")),
) -> list[dict]:
    with get_session() as session:
        requests = (
            session.query(ApprovalRequest)
            .filter_by(status=status)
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
            out.append(
                {
                    "id": req.id,
                    "post_id": req.post_id,
                    "topic_name": topic.topic_name if topic else None,
                    "caption": version.caption if version else None,
                    "platform": platform.name if platform else None,
                    "version_number": req.version_number,
                    "status": req.status,
                    "requested_by": requester.name if requester else "Unknown",
                    "requested_by_email": requester.email if requester else None,
                    "requested_at": req.requested_at.isoformat() if req.requested_at else None,
                    "reviewed_by": reviewer.name if reviewer else None,
                    "reviewed_at": req.reviewed_at.isoformat() if req.reviewed_at else None,
                    "review_note": req.review_note,
                }
            )
        return out


class RejectApprovalRequest(BaseModel):
    note: str | None = None


@router.post("/approval-requests/{request_id}/approve")
def approve_request(
    request_id: int, current_user: CurrentUser = Depends(require_roles("marketing_head", "admin"))
) -> dict:
    with get_session() as session:
        req = session.get(ApprovalRequest, request_id)
        if req is None:
            raise HTTPException(status_code=404, detail="Approval request not found.")
        if req.status != "pending":
            raise HTTPException(status_code=400, detail=f"This request is already {req.status}.")

        post = session.get(Post, req.post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="Post not found.")
        platform = session.get(Platform, req.platform_id)
        if platform is None:
            raise HTTPException(status_code=404, detail="Platform not found.")

        versions = session.query(PostVersion).filter_by(post_id=req.post_id, platform_id=req.platform_id).all()
        version = next((v for v in versions if v.version_number == req.version_number), None)
        if version is None:
            raise HTTPException(status_code=404, detail="Version not found for this post/platform.")

        _set_chosen(session, post, platform, versions, version, current_user, True)

        req.status = "approved"
        req.reviewed_by_id = current_user.id
        req.reviewed_at = datetime.now(timezone.utc)

        session.add(
            AuditLog(
                user_id=current_user.id,
                action="approve_request",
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
    current_user: CurrentUser = Depends(require_roles("marketing_head", "admin")),
) -> dict:
    with get_session() as session:
        req = session.get(ApprovalRequest, request_id)
        if req is None:
            raise HTTPException(status_code=404, detail="Approval request not found.")
        if req.status != "pending":
            raise HTTPException(status_code=400, detail=f"This request is already {req.status}.")

        req.status = "rejected"
        req.reviewed_by_id = current_user.id
        req.reviewed_at = datetime.now(timezone.utc)
        req.review_note = payload.note

        session.add(
            AuditLog(
                user_id=current_user.id,
                action="reject_request",
                entity_type="post",
                entity_id=str(req.post_id),
                details={"request_id": request_id, "note": payload.note},
            )
        )
        # This session doesn't autoflush - without this, _recompute_status's
        # own query below would still see this row as "pending".
        session.flush()

        post = session.get(Post, req.post_id)
        platform = session.get(Platform, req.platform_id)
        if post is not None and platform is not None:
            versions = (
                session.query(PostVersion).filter_by(post_id=req.post_id, platform_id=req.platform_id).all()
            )
            _recompute_status(session, post, platform, versions)
        post_id = req.post_id

    return get_post(post_id)


class RegenerateVersionRequest(BaseModel):
    platform: str
    version_number: int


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
        # Reuse whatever shape this version already had, so a plain
        # "regenerate" doesn't randomly flip a post from e.g. carousel to
        # one-pager; a version written before `layout` existed falls back
        # to "auto", same as the model picking fresh.
        source_layout = source_version.layout or "auto"

    try:
        versions, _, _ = _run_content_llm(
            topic_id, payload.platform, version_count=1, config=config, layout=source_layout
        )
    except _ContentGenerationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    v = versions[0]
    with get_session() as session:
        session.add(
            PostVersion(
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
            )
        )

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
    type: str  # "text" | "logo" | "asset"
    x: float
    y: float
    width: float
    height: float
    text: str | None = None
    asset_link: str | None = None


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
        validation_warnings = validation.check_single_caption(new_caption)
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
            image_layers = [layer.model_dump() for layer in payload.staged_layers]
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
        )

    with get_session() as session:
        session.add(
            PostVersion(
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
            )
        )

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


@router.post("/posts/{post_id}/edit-version-ai")
def edit_version_ai(
    post_id: int, payload: EditVersionAIRequest, current_user: CurrentUser = Depends(get_current_user)
) -> dict:
    """AI-assisted edit: the Edit agent rewrites the version based on a
    plain-English change request, grounded in the same source material as
    the original - it cannot use the request to smuggle in new facts.
    Always writes a NEW version; the source version is never touched.
    regenerate_image additionally asks the Image Prompt + Visual agents
    (always gpt-image-2) to draw a fresh image matching the edited text."""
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

        ctx = _post_context(session, post)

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
            source_title=ctx["source_title"],
            transcript_excerpt=ctx["transcript_excerpt"],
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
            image_layers = [layer.model_dump() for layer in payload.staged_layers]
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
        )

    with get_session() as session:
        session.add(
            PostVersion(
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
            )
        )

        session.add(
            AuditLog(
                user_id=current_user.id,
                action="content_edit_ai",
                entity_type="post",
                entity_id=str(post_id),
                details={
                    "platform": payload.platform,
                    "source_version": payload.version_number,
                    "new_version": next_number,
                    "change_request": payload.change_request,
                    "regenerated_image": payload.regenerate_image,
                },
            )
        )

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

    layer_dicts = [layer.model_dump() for layer in payload.layers]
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
    return FileResponse(path, media_type="image/png")


@router.get("/selected")
def list_selected_content(industry: str | None = None) -> list[dict]:
    """The durable, queryable record of approved content - what was actually
    chosen, with its image, decoupled from the live Post/PostVersion rows."""
    with get_session() as session:
        query = session.query(SelectedContent)
        if industry:
            industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
            if industry_row is None:
                return []
            query = query.join(Post, SelectedContent.post_id == Post.id).filter(
                Post.industry_id == industry_row.id
            )

        rows = query.order_by(SelectedContent.chosen_at.desc()).all()
        out = []
        for row in rows:
            topic = session.get(TopicRow, row.topic_id) if row.topic_id else None
            platform = session.get(Platform, row.platform_id)
            chosen_by = session.get(User, row.chosen_by_id) if row.chosen_by_id else None
            out.append(
                {
                    "id": row.id,
                    "post_id": row.post_id,
                    "topic_id": row.topic_id,
                    "topic_name": topic.topic_name if topic else None,
                    "platform": platform.name if platform else None,
                    "version_number": row.version_number,
                    "caption": row.caption,
                    "hashtags": row.hashtags,
                    "image_text": row.image_text,
                    "image_brief": row.image_brief,
                    "image_url": f"/content/images/{row.image_link}" if row.image_link else None,
                    "chosen_by": chosen_by.name if chosen_by else None,
                    "chosen_at": row.chosen_at.isoformat() if row.chosen_at else None,
                }
            )
        return out
