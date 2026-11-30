"""The Edit Prompt agent: turns a raw canvas-edit request ("add a small
teddy bear") into a proper sticker-generation brief for the Visual agent -
the same "an agent writes thoughtful text, a separate step turns it into
pixels" split the main Image Prompt agent (image_prompt_client.py) already
uses for the first generation, now applied to canvas edits too instead of
forwarding the user's raw words straight to the image model with a generic
suffix bolted on.

Critically, this is what lets an added object match the picture's own
established look: it's given that picture's own image_brief (the Image
Prompt agent's original brief - written when the image was first
generated, so it already says what color palette/rendering style/mood the
picture uses) and told to match it, rather than guessing a style from
scratch and often drifting into a mismatched photorealistic result.
"""
from __future__ import annotations

import base64
import json
import logging
from typing import Any

from openai import APIError, OpenAI

from research_agent.config import AzureOpenAIConfig

logger = logging.getLogger(__name__)

_STYLE_DESCRIPTION_PROMPT = (
    "Describe this image's own color palette, rendering style (e.g. flat vector illustration vs. "
    "photorealistic photo vs. 3D render) and overall mood in 2-3 sentences, so another image model "
    "can match it when adding something new to the picture. Describe only the visual style - not "
    "the content, subject matter or any text in the image."
)

SYSTEM_PROMPT = """You write a brief for an image-generation model that will create ONE isolated \
object, icon or text graphic, on its own transparent background, to be pasted into an existing \
social media graphic afterward by separate code - you do not draw anything yourself.

The existing image's own style (written when it was first generated - matching this exactly is \
the single most important part of your job, so the new piece looks like it was always part of the \
same picture, not pasted in from somewhere else):
{image_brief}

What the user asked to add: "{user_prompt}"

Write one brief, in English, that:
- Describes a single, isolated object, icon, or text graphic - nothing else: no scene, no \
background elements, no other objects.
- Matches the existing image's own color palette, rendering style (e.g. flat vector illustration \
vs. photorealistic photo vs. 3D render - whichever the existing style above actually is) and overall \
mood as closely as possible.
- States plainly that the background must be fully transparent, the subject centered and filling \
most of the frame, with no drop shadow and no background color/gradient of its own.
- Is faithful to what the user asked for - does not invent extra unrelated details, does not change \
what was asked into something else.
- Is 2-4 sentences, specific enough for an image model to act on, with no preamble like "Here is a \
brief:"."""

_TOOL_SCHEMA = {
    "type": "function",
    "name": "submit_sticker_brief",
    "description": "Submit the written sticker brief.",
    "parameters": {
        "type": "object",
        "properties": {"sticker_brief": {"type": "string"}},
        "required": ["sticker_brief"],
        "additionalProperties": False,
    },
    "strict": True,
}


class EditPromptError(Exception):
    pass


class EditPromptLLM:
    def __init__(self, config: AzureOpenAIConfig):
        if not config.endpoint or not config.api_key or not config.deployment:
            raise EditPromptError(
                "Edit Prompt model is not configured: set AZURE_OPENAI_ENDPOINT, "
                "AZURE_OPENAI_API_KEY and AZURE_OPENAI_IMAGE_PROMPT_DEPLOYMENT (or "
                "AZURE_OPENAI_RESEARCH_DEPLOYMENT as a fallback) - see backend/.env.example."
            )
        self._config = config
        self._client = OpenAI(base_url=config.endpoint, api_key=config.api_key)

    def write_sticker_brief(self, *, user_prompt: str, image_brief: str | None) -> str:
        instructions = SYSTEM_PROMPT.format(
            image_brief=image_brief or "(not available - use a clean, modern flat illustration style)",
            user_prompt=user_prompt,
        )
        kwargs: dict[str, Any] = dict(
            model=self._config.deployment,
            instructions=instructions,
            input="Write the sticker brief.",
            tools=[_TOOL_SCHEMA],
            tool_choice={"type": "function", "name": "submit_sticker_brief"},
        )
        try:
            response = self._client.responses.create(**kwargs)
        except APIError as exc:
            raise EditPromptError(f"Edit Prompt model call failed: {exc}") from exc

        call_item = next(
            (
                item
                for item in response.output
                if getattr(item, "type", None) == "function_call"
                and getattr(item, "name", None) == "submit_sticker_brief"
            ),
            None,
        )
        if call_item is None:
            raise EditPromptError("model did not return a tool call")

        try:
            payload = json.loads(call_item.arguments)
        except json.JSONDecodeError as exc:
            raise EditPromptError(f"model returned invalid JSON: {exc}") from exc

        brief = str(payload.get("sticker_brief", "")).strip()
        if not brief:
            raise EditPromptError("model returned an empty sticker brief")
        return brief

    def describe_image_style(self, image_png_bytes: bytes) -> str:
        """Last-resort fallback for write_sticker_brief's image_brief
        context: a cheap vision call that looks at the real pixels and
        describes the image's own style directly, for when no PostVersion
        has a stored image_brief at all (see
        app.routers.content._lookup_image_brief) - better than silently
        falling back to a generic guess every time.
        """
        b64 = base64.b64encode(image_png_bytes).decode()
        try:
            response = self._client.responses.create(
                model=self._config.deployment,
                input=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "input_text", "text": _STYLE_DESCRIPTION_PROMPT},
                            {"type": "input_image", "image_url": f"data:image/png;base64,{b64}"},
                        ],
                    }
                ],
            )
        except APIError as exc:
            raise EditPromptError(f"vision style-description call failed: {exc}") from exc

        text = (getattr(response, "output_text", None) or "").strip()
        if not text:
            raise EditPromptError("vision model returned no style description")
        return text
