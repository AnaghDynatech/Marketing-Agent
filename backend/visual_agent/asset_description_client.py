"""Writes a brand asset's "when should it be used?" description.

Text only: the model sees the asset's name, type, file name, an optional draft the user
already typed, and the other assets' descriptions (so it can write one that is clearly
different). It never sees the file itself - an asset's pixels are never sent to a model
(see app.routers.assets).
"""
from __future__ import annotations

import json
import logging
from typing import Any, Sequence

from openai import APIError, OpenAI

from research_agent.config import AzureOpenAIConfig

from .asset_descriptions import MAX_DESCRIPTION_LENGTH, AssetRef

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You write the usage note for one brand asset (a logo, badge, icon, font, \
background or brand guide). Two other AI agents read only this note, plus the asset's name and \
type, to decide whether to place the asset on a LinkedIn post image. A good note lets them pick \
the right asset for the right post, and leave it out otherwise.

Write one or two plain sentences, at most {limit} characters, that say:
- which posts or occasions it is for (the topic, product, partner or campaign), and
- a clear limit: when NOT to use it.

Rules:
- Use only what the name, type and file name tell you. Never invent facts (certification levels, \
dates, partners, products) that are not in them. If the name is thin, give conservative guidance \
(for example "Use only on posts that mention ...") rather than guessing details.
- Be specific, not salesy. No filler such as "high quality", "professional" or "eye-catching".
- Do not repeat the name as the whole note.
- It must be clearly different from every other asset's note listed below, even for similar \
assets: say what sets THIS one apart (a different partner, product, colour version or occasion).
{draft_block}
Other assets already in the library (name - type: note):
{others_block}
{problems_block}"""

_TOOL_SCHEMA = {
    "type": "function",
    "name": "submit_description",
    "description": "Submit the usage note for the asset.",
    "parameters": {
        "type": "object",
        "properties": {
            "description": {
                "type": "string",
                "description": f"The usage note, plain sentences, at most {MAX_DESCRIPTION_LENGTH} characters.",
            },
        },
        "required": ["description"],
        "additionalProperties": False,
    },
    "strict": True,
}


class AssetDescriptionError(Exception):
    pass


def write_description(
    config: AzureOpenAIConfig,
    *,
    name: str,
    asset_type: str,
    filename: str | None,
    draft: str | None,
    others: Sequence[AssetRef],
    problems: Sequence[str] = (),
) -> str:
    """Returns the model's note (not yet trimmed). Raises AssetDescriptionError if the call fails."""
    if not config.endpoint or not config.api_key or not config.deployment:
        raise AssetDescriptionError("The AI model isn't configured on the server.")

    others_block = (
        "\n".join(f"- {o.name} - {o.asset_type}: {o.description or '(no note)'}" for o in others)
        or "(none yet)"
    )
    draft_block = (
        f'\nThe user already started a note. Keep their facts and improve it:\n"{draft.strip()}"\n'
        if draft and draft.strip()
        else ""
    )
    problems_block = (
        "\nYour previous attempt was rejected. Fix this:\n" + "\n".join(f"- {p}" for p in problems)
        if problems
        else ""
    )
    instructions = SYSTEM_PROMPT.format(
        limit=MAX_DESCRIPTION_LENGTH,
        draft_block=draft_block,
        others_block=others_block,
        problems_block=problems_block,
    )
    asset_line = f'Name: "{name.strip()}"\nType: {asset_type.strip() or "other"}'
    if filename:
        asset_line += f"\nFile name: {filename}"

    client = OpenAI(base_url=config.endpoint, api_key=config.api_key)
    kwargs: dict[str, Any] = dict(
        model=config.deployment,
        instructions=instructions,
        input=asset_line,
        tools=[_TOOL_SCHEMA],
        tool_choice={"type": "function", "name": "submit_description"},
    )
    try:
        response = client.responses.create(**kwargs)
    except APIError as exc:
        logger.warning("asset description model call failed: %s", exc)
        raise AssetDescriptionError("The AI model couldn't be reached. Try again in a moment.") from exc

    call_item = next(
        (
            item
            for item in response.output
            if getattr(item, "type", None) == "function_call" and getattr(item, "name", None) == "submit_description"
        ),
        None,
    )
    if call_item is None:
        raise AssetDescriptionError("The AI model didn't return a description. Try again.")
    try:
        payload = json.loads(call_item.arguments)
    except json.JSONDecodeError as exc:
        raise AssetDescriptionError("The AI model returned something unreadable. Try again.") from exc

    text = str(payload.get("description", "")).strip()
    if not text:
        raise AssetDescriptionError("The AI model returned an empty description. Try again.")
    return text
