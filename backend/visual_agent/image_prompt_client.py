"""The Image Prompt agent: a text model turns a chosen post version's
industry/platform/topic/caption/description/tags into a written brief for the
image model to follow - per the architecture doc, this agent only writes
text, it never touches pixels itself.

The persona in the brief changes per platform (LinkedIn today; Instagram/
Facebook are placeholders for when those platforms get enabled) - a LinkedIn
image brief and an Instagram one call for different expertise and style, the
same way a human hired specifically for LinkedIn content would write a
different brief than one hired for Instagram.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from openai import APIError, OpenAI

from research_agent.config import AzureOpenAIConfig

logger = logging.getLogger(__name__)

PLATFORM_PERSONAS: dict[str, str] = {
    "LinkedIn": (
        "You are an expert LinkedIn visual content creator for B2B brands, with years of "
        "experience turning a topic, caption, short description and hashtags into a single "
        "scroll-stopping, professional image brief that performs well in the LinkedIn feed."
    ),
    # Placeholders for when these platforms are enabled - same shape, swap in
    # platform-appropriate style guidance rather than reusing LinkedIn's.
    "Instagram": (
        "You are an expert Instagram visual content creator, experienced at turning a topic, "
        "caption, short description and hashtags into a vibrant, highly visual image brief "
        "suited to Instagram's feed."
    ),
    "Facebook": (
        "You are an expert Facebook visual content creator, experienced at turning a topic, "
        "caption, short description and hashtags into a friendly, approachable image brief "
        "suited to Facebook's feed."
    ),
}

_DEFAULT_PERSONA = (
    "You are an expert {platform} visual content creator, experienced at turning a topic, "
    "caption, short description and hashtags into an image brief suited to that platform."
)


def _persona_for_platform(platform: str) -> str:
    return PLATFORM_PERSONAS.get(platform, _DEFAULT_PERSONA.format(platform=platform))


SYSTEM_PROMPT = """{persona} You write a visual brief for an image-generation model - you do not \
draw anything yourself, only describe what the image should look like.

Context:
- industry: {industry}
- topic: {topic_name}
- caption: {caption}
- short description: {short_brief}
- hashtags: {hashtags_str}
- brand: {brand_name}
- other brand assets on file that MAY apply to this specific post (name: when to use it): \
{available_assets_str}
{visual_direction_block}
Write one image brief, in English, that:
- Describes a single, clean, professional social-media graphic (not a photo collage, not a meme).
- The top ~40% of the image is a single reserved band where a real company logo (top-left corner) \
AND the post's headline text (across the rest of the band) get placed afterward by separate code, not \
by you - so keep this entire band free of any artwork or text of your own; do not render any words, \
letters or headline anywhere in the image yourself. This must NOT be a separate flat-colored block, \
band or rectangle sitting on top of a different background below it - that looks like a pasted-on \
sticker. Instead, continue the exact same background, palette and gradient you use for the rest of \
the image seamlessly into this band, just keeping this band's tone light/pale enough (the palest part \
of your gradient, or a soft light tint of your main color) that dark text and a dark logo both stay \
clearly legible when placed on top of it there afterward - never an unrelated beige, cream or white box.
- If the image includes a software/app/product mockup or UI screen, that mockup may show GENERIC \
placeholder chrome only: plain window controls, generic icons, plain labels like "Draft" or "Review" - \
it must never invent its own product name, wordmark or logo anywhere in the image, in the mockup or \
outside it. DynaTech's real logo (placed afterward by code, in the reserved top strip only) is the \
ONLY brand identity allowed to appear anywhere in this image - no fictional app name, company name or \
icon-plus-wordmark lockup of any kind, even as mockup "chrome".
{eye_catcher_rule}- If, and only if, one of the "other brand assets" above genuinely applies to this topic, also \
reserves a small plain, uncluttered patch in a bottom corner (away from the header band and any \
other callout) for it - describe that corner as empty space only, never describe or draw the \
asset's actual logo/badge artwork yourself; the real asset gets placed there afterward by separate \
code, exactly like the brand logo. If no listed asset applies, skip this entirely.
{primary_visual_rule}- Describes composition, mood and a color palette that reads as confident and modern - blue and \
purple tones fit a Microsoft-partner brand unless the topic suggests otherwise.
- Does not describe any real person, logo, trademark or brand mark beyond the brand name given - \
image models cannot reliably reproduce a specific logo from a text description alone.
{avoid_rule}- Is 4-6 sentences, specific enough for an image model to act on, with no preamble like "Here is a \
brief:"."""

_TOOL_SCHEMA = {
    "type": "function",
    "name": "submit_image_brief",
    "description": "Submit the written image brief.",
    "parameters": {
        "type": "object",
        "properties": {"image_brief": {"type": "string"}},
        "required": ["image_brief"],
        "additionalProperties": False,
    },
    "strict": True,
}


class ImagePromptError(Exception):
    pass


def _function_call_item(response, name: str):
    return next(
        (
            item
            for item in response.output
            if getattr(item, "type", None) == "function_call" and getattr(item, "name", None) == name
        ),
        None,
    )


def visual_direction_prompt_bits(visual_direction: dict | None, industry: str) -> dict[str, str]:
    """Turns a Content Agent `visual_direction` block into the four prompt
    fragments SYSTEM_PROMPT needs, falling back to this agent's own original
    guesses when no visual_direction was given (older callers, or a version
    generated before this field existed) - pure string logic, no API call,
    so it's unit-tested directly rather than through a mocked model response."""
    vd = visual_direction or {}
    primary_visual = str(vd.get("primary_visual") or "").strip()
    eye_catcher_needed = bool(vd.get("eye_catcher_needed"))
    eye_catcher_text = str(vd.get("eye_catcher_text") or "").strip()
    avoid = [str(a).strip() for a in (vd.get("avoid") or []) if str(a).strip()]

    if visual_direction:
        direction_bits = [f"primary visual = {primary_visual or '(none given - keep it generic)'}"]
        direction_bits.append(
            f"eye-catcher = {eye_catcher_text}" if eye_catcher_needed and eye_catcher_text else "eye-catcher = none - do not add one"
        )
        if avoid:
            direction_bits.append("avoid showing = " + "; ".join(avoid))
        visual_direction_block = (
            "- image content guidance from the content team (grounded in the real source; "
            "follow it, do not guess your own instead): " + "; ".join(direction_bits) + "\n"
        )
    else:
        visual_direction_block = ""

    if visual_direction:
        if eye_catcher_needed and eye_catcher_text:
            eye_catcher_rule = (
                f'- Also describes one small badge or eyebrow label elsewhere in the image (never '
                f'overlapping the header band or the main headline) that reads "{eye_catcher_text}" - '
                f"short, bold, visually distinct from the main headline.\n"
            )
        else:
            eye_catcher_rule = (
                "- Does not add any extra badge, callout or eyebrow label beyond the header band and "
                "the main headline - the content team decided this post does not need one.\n"
            )
    else:
        eye_catcher_rule = (
            "- Also describes one additional callout elsewhere in the image (never overlapping the "
            "header band or the main headline): a clearly bordered square or rounded-rectangle box "
            "containing one short, bold key phrase (3 to 6 words, drawn from the hashtags or short "
            "description above) - a feature highlight or key-stat tag, visually distinct from the main "
            "headline.\n"
        )

    if primary_visual:
        primary_visual_rule = (
            f"- Depicts this specific scene, exactly as directed by the content team: {primary_visual}\n"
        )
    else:
        primary_visual_rule = (
            "- Describes one concrete, specific illustrative scene tied directly to this exact topic "
            "(not a generic abstract tech pattern of circuits or brain networks) - picture what someone "
            f"in {industry} would actually recognize from the topic, caption and short description above.\n"
        )

    avoid_rule = f"- Does not depict any of the following: {'; '.join(avoid)}.\n" if avoid else ""

    return {
        "visual_direction_block": visual_direction_block,
        "eye_catcher_rule": eye_catcher_rule,
        "primary_visual_rule": primary_visual_rule,
        "avoid_rule": avoid_rule,
    }


class ImagePromptLLM:
    def __init__(self, config: AzureOpenAIConfig):
        if not config.endpoint or not config.api_key or not config.deployment:
            raise ImagePromptError(
                "Image Prompt model is not configured: set AZURE_OPENAI_ENDPOINT, "
                "AZURE_OPENAI_API_KEY and AZURE_OPENAI_IMAGE_PROMPT_DEPLOYMENT (or "
                "AZURE_OPENAI_RESEARCH_DEPLOYMENT as a fallback) - see backend/.env.example."
            )
        self._config = config
        self._client = OpenAI(base_url=config.endpoint, api_key=config.api_key)

    def write_brief(
        self,
        *,
        industry: str,
        platform: str,
        topic_name: str,
        caption: str,
        image_text: str,
        short_brief: str = "",
        hashtags: list[str] | None = None,
        brand_name: str = "the company",
        available_assets: list[dict] | None = None,
        visual_direction: dict | None = None,
    ) -> str:
        # Only the asset's name/type/description (plain text) ever reaches the
        # model - never its file bytes. The model can only decide whether to
        # reserve space in its written brief; the real pixels are placed by
        # code afterward (visual_agent/compositor.py), never by this model.
        if available_assets:
            available_assets_str = "; ".join(
                f"{a.get('name', 'asset')} ({a.get('asset_type', 'asset')}) - "
                f"{a.get('description') or 'no usage note given'}"
                for a in available_assets
            )
        else:
            available_assets_str = "(none on file)"

        # visual_direction comes from the Content Agent, grounded in the real
        # source material - when given, it replaces this agent's own guesses
        # about what the picture should show and whether it needs a badge/
        # eyebrow callout, rather than this agent inventing both from scratch.
        instructions = SYSTEM_PROMPT.format(
            persona=_persona_for_platform(platform),
            industry=industry,
            topic_name=topic_name,
            caption=caption,
            short_brief=short_brief or "(none given)",
            hashtags_str=", ".join(hashtags) if hashtags else "(none given)",
            image_text=image_text,
            brand_name=brand_name,
            available_assets_str=available_assets_str,
            **visual_direction_prompt_bits(visual_direction, industry),
        )

        kwargs: dict[str, Any] = dict(
            model=self._config.deployment,
            instructions=instructions,
            input="Write the image brief.",
            tools=[_TOOL_SCHEMA],
            tool_choice={"type": "function", "name": "submit_image_brief"},
        )
        try:
            response = self._client.responses.create(**kwargs)
        except APIError as exc:
            raise ImagePromptError(f"Image Prompt model call failed: {exc}") from exc

        call_item = _function_call_item(response, "submit_image_brief")
        if call_item is None:
            raise ImagePromptError("model did not return a tool call")

        try:
            payload = json.loads(call_item.arguments)
        except json.JSONDecodeError as exc:
            raise ImagePromptError(f"model returned invalid JSON: {exc}") from exc

        brief = str(payload.get("image_brief", "")).strip()
        if not brief:
            raise ImagePromptError("model returned an empty image brief")
        return brief
