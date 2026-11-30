"""Decides whether a canvas edit prompt names a real, already-uploaded
brand asset (by name or description) rather than describing something new
to generate. Used only as a fallback after the free, instant exact-name
check in app.routers.content._find_asset_for_prompt comes up empty - so a
natural phrasing like "add our Microsoft partner badge" still resolves to
the real asset, not just its literal name.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from openai import APIError, OpenAI

from research_agent.config import AzureOpenAIConfig

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You decide whether a short image-editing instruction is asking to place one \
specific, real, already-uploaded brand asset - not inventing or drawing a new one from scratch.

Available assets (id: name - description):
{assets_block}

Instruction: "{prompt}"

Only answer with an asset's id if the instruction clearly refers to that specific asset (by name, \
or an unambiguous match to its description). If the instruction describes something new to draw \
or generate instead - even if loosely similar in subject - or doesn't clearly point to one specific \
listed asset, answer with no id. When genuinely unsure, prefer no id."""

_TOOL_SCHEMA = {
    "type": "function",
    "name": "submit_asset_match",
    "description": "Submit which uploaded asset (if any) the instruction refers to.",
    "parameters": {
        "type": "object",
        "properties": {
            "asset_id": {
                "type": ["integer", "null"],
                "description": "The matching asset's id, or null if none clearly matches.",
            },
        },
        "required": ["asset_id"],
        "additionalProperties": False,
    },
    "strict": True,
}


class AssetMatchError(Exception):
    pass


def find_matching_asset_id(config: AzureOpenAIConfig, prompt: str, assets: list[dict]) -> int | None:
    """`assets`: list of {"id": int, "name": str, "description": str | None}.
    Returns the matched asset's id, or None if nothing matches confidently
    (including on any model/parsing failure - never raises for that, only
    for a genuine call failure, see AssetMatchError)."""
    if not assets:
        return None

    assets_block = "\n".join(
        f"{a['id']}: {a['name']} - {a.get('description') or '(no description)'}" for a in assets
    )
    client = OpenAI(base_url=config.endpoint, api_key=config.api_key)
    instructions = SYSTEM_PROMPT.format(assets_block=assets_block, prompt=prompt)

    kwargs: dict[str, Any] = dict(
        model=config.deployment,
        instructions=instructions,
        input="Decide.",
        tools=[_TOOL_SCHEMA],
        tool_choice={"type": "function", "name": "submit_asset_match"},
    )
    try:
        response = client.responses.create(**kwargs)
    except APIError as exc:
        raise AssetMatchError(f"asset-match model call failed: {exc}") from exc

    call_item = next(
        (
            item
            for item in response.output
            if getattr(item, "type", None) == "function_call" and getattr(item, "name", None) == "submit_asset_match"
        ),
        None,
    )
    if call_item is None:
        return None
    try:
        payload = json.loads(call_item.arguments)
    except json.JSONDecodeError:
        return None

    asset_id = payload.get("asset_id")
    valid_ids = {a["id"] for a in assets}
    return asset_id if asset_id in valid_ids else None
