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

from content_agent import usage as usage_log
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


# The picture of a post (visual_agent/post_design.py, 18 Dec 2026): the code shows it in its own frame beside the text
# (where, and in what frame, changes from image to image) and draws the logo and all the text; the image model paints
# only the picture, which nothing covers.
SYSTEM_PROMPT = """{persona} You write a visual brief for an image-generation model - you do not \
draw anything yourself, only describe what the image should look like.

Context:
- industry: {industry}
- topic: {topic_name}
- caption: {caption}
- short description: {short_brief}
- hashtags: {hashtags_str}
- brand: {brand_name}
{visual_direction_block}
This image is the picture of a social-media post. Separate code shows it in its own frame beside a text panel \
that holds the company logo, the headline and a few key points - the text never covers the picture, so the picture \
must be complete and clear on its own.
Write one image brief, in English, that:
{picture_rule}- Describes one clean, professional picture (not a photo collage, not a meme) with a continuous \
background that fills the whole canvas edge to edge - no plain margins, blank bands or empty frames.
- Asks for no words, letters, numbers, headline, logo, badge or label anywhere in the image; a screen or device may \
show only generic, unreadable interface shapes, never a product name, wordmark or logo.
{primary_visual_rule}- Uses a modern, clean style: soft light, gentle depth of field so the main subject stays \
sharp, and colours that sit well beside deep indigo and bright sky-blue brand colours, with at most a touch of \
fresh green.
- Shapes any cards, frames or panels in the scene as squares or rectangles with only one or two rounded corners \
(for example the top-right and bottom-left corners rounded, the other two sharp) - not pills or circles.
- Has no thin connector lines, arrows or dotted lines linking elements, and no empty decorative frames or blank \
shapes.
- Shows no human face anywhere: no portraits and no person looking at the camera, even if the scene above mentions \
people. When a person helps the story, show only their hands (for example hands holding a tablet) or a figure \
from behind, out of focus.
- Does not describe any real person, logo, trademark or brand mark - image models cannot reliably reproduce a \
specific logo from a text description alone.
{avoid_rule}- Is 5-7 sentences, specific enough for an image model to act on, with no preamble like "Here is a \
brief:"."""

def picture_rule(size: tuple[int, int] | None) -> str:
    """The prompt line on the picture's shape: it is asked for in the shape of its frame (post_design.py
    DesignPlan.picture_size), and nothing in it may touch an edge, since the frame may trim a few percent there."""
    width, height = size or (1024, 1024)
    if width > height * 1.1:
        shape = "a landscape picture (about 3:2)"
    elif height > width * 1.1:
        shape = "a portrait picture (about 2:3)"
    else:
        shape = "a square picture"
    return (
        f"- Asks for {shape}, composed for that shape: the main subject large and near the centre, and every object "
        "completely inside the picture, a little away from all four edges - nothing cut off at an edge, since the "
        "frame may trim a few percent there.\n"
    )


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
    """Turns a Content Agent `visual_direction` block into the three prompt
    fragments SYSTEM_PROMPT needs, falling back to this agent's own original
    guesses when no visual_direction was given (older callers, or a version
    generated before this field existed) - pure string logic, no API call,
    so it's unit-tested directly rather than through a mocked model response.

    The eye-catcher is not passed on: the picture carries no text at all, and
    the code draws the eye-catcher as the label on the text panel
    (post_design.py)."""
    vd = visual_direction or {}
    primary_visual = str(vd.get("primary_visual") or "").strip()
    avoid = [str(a).strip() for a in (vd.get("avoid") or []) if str(a).strip()]

    if visual_direction:
        direction_bits = [f"primary visual = {primary_visual or '(none given - keep it generic)'}"]
        if avoid:
            direction_bits.append("avoid showing = " + "; ".join(avoid))
        visual_direction_block = (
            "- image content guidance from the content team (grounded in the real source; "
            "follow it, do not guess your own instead): " + "; ".join(direction_bits) + "\n"
        )
    else:
        visual_direction_block = ""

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
        short_brief: str = "",
        hashtags: list[str] | None = None,
        brand_name: str = "the company",
        visual_direction: dict | None = None,
        picture_size: tuple[int, int] | None = None,
    ) -> str:
        """The brief for a post's picture. picture_size: the size it is asked for in, the shape of its frame
        (post_design.DesignPlan.picture_size). visual_direction comes from the Content Agent, grounded in the real
        source material - when given, it replaces this agent's own guess about what the picture should show. No
        brand asset is described: the code puts the logo and any other asset beside the text itself."""
        instructions = SYSTEM_PROMPT.format(
            persona=_persona_for_platform(platform),
            industry=industry,
            topic_name=topic_name,
            caption=caption,
            short_brief=short_brief or "(none given)",
            hashtags_str=", ".join(hashtags) if hashtags else "(none given)",
            brand_name=brand_name,
            picture_rule=picture_rule(picture_size),
            **visual_direction_prompt_bits(visual_direction, industry),
        )
        return self._request_brief(instructions)

    def _request_brief(self, instructions: str) -> str:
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
        usage_log.record(response, "image_brief", self._config.deployment)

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
