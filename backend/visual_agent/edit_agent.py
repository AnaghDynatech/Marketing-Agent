"""The Edit Agent's image side - matches the architecture doc's Edit agent
spec ("Changes the image, font, image text or post description... gpt-5.4
and MAI-Image-2.6 for image changes"). content_agent.edit_client.EditLLM is
the same Edit Agent's text side (caption/hashtags/image_text/
post_description); this is the counterpart for "change the image" - one
place that performs a canvas edit request end to end, so the backend
endpoint is a thin HTTP wrapper around one coherent operation instead of
several loosely-connected calls.
"""
from __future__ import annotations

import logging
from pathlib import Path

from research_agent.config import AzureOpenAIConfig

from .asset_match_client import AssetMatchError, find_matching_asset_id
from .compositor import (
    composite_fill,
    crop_back,
    image_size,
    invert_selection_mask,
    letterbox_to_size,
    nearest_supported_size,
    paste_matched_asset,
    paste_sticker_bytes,
)
from .config import VisualConfig
from .edit_prompt_client import EditPromptError, EditPromptLLM
from .visual_client import SUPPORTED_FILL_SIZES, VisualAgent, VisualAgentError, build_fill_prompt

logger = logging.getLogger(__name__)


class ImageEditAgentError(Exception):
    pass


class ImageEditAgent:
    """Performs one canvas "add something to the selection" request:

    1. If the prompt names a real, already-uploaded brand asset (by name or
       description), paste its actual pixels directly - no model call at
       all, so a logo/badge is never redrawn or distorted.
    2. Otherwise, write a style-matched brief (grounded in the picture's own
       established look, via the Edit Prompt agent) and generate + composite
       a new transparent-background sticker.

    Deliberately does NOT try to blend-edit existing pixels in place -
    replaced an earlier masked-edit approach (asking the model to paint new
    content directly into the existing picture): unreliable on this
    deployment (confirmed live) - it would often generate a photorealistic
    result with its own black studio backdrop that clashed with the
    picture's actual illustration style, a style mismatch no amount of
    better masking could fix, since the problem was the model's chosen
    content/style, not pixels outside a selection. Trade-off accepted
    knowingly: this can only ADD a new object over the selection, not
    blend-edit what's already there.
    """

    def __init__(self, *, text_config: AzureOpenAIConfig, visual_config: VisualConfig):
        self._text_config = text_config
        self._visual_config = visual_config

    def edit_region(
        self,
        *,
        original_bytes: bytes,
        mask_bytes: bytes,
        prompt: str,
        image_brief: str | None,
        candidate_assets: list[dict],
    ) -> tuple[bytes, dict]:
        """`candidate_assets`: [{"id", "name", "description", "path"}, ...] -
        every raster brand asset, pre-filtered and resolved to a real file
        path by the caller (this agent stays DB/storage-agnostic, same
        reasoning as compositor.py's functions taking a Path instead of an
        asset row).

        Returns (final_png_bytes, details) - `details` is plain data for the
        caller's own audit log, not interpreted here.
        """
        matched = self._match_asset(prompt, candidate_assets)
        if matched is not None:
            final_bytes = paste_matched_asset(original_bytes, Path(matched["path"]), mask_bytes)
            return final_bytes, {"mechanism": "asset_paste", "asset_id": matched["id"]}

        try:
            sticker_brief = EditPromptLLM(self._text_config).write_sticker_brief(
                user_prompt=prompt, image_brief=image_brief
            )
        except EditPromptError as exc:
            raise ImageEditAgentError(str(exc)) from exc
        try:
            sticker_bytes = VisualAgent(self._visual_config).generate_sticker(sticker_brief)
        except VisualAgentError as exc:
            raise ImageEditAgentError(str(exc)) from exc
        final_bytes = paste_sticker_bytes(original_bytes, sticker_bytes, mask_bytes)
        return final_bytes, {"mechanism": "sticker_generation", "sticker_brief": sticker_brief}

    def fill_region(
        self,
        *,
        original_bytes: bytes,
        selection_mask_bytes: bytes,
        prompt: str,
        n: int,
    ) -> list[bytes]:
        """Fill mode: the model sees the real picture and edits only the
        selection in place (VisualAgent.fill_region), blended back in with
        compositor.composite_fill's byte-exact-outside-the-feather-band
        guarantee - unlike edit_region/sticker mode, which never shows the
        model the original image at all. Returns up to `n` finished,
        already-composited candidate images for the caller to offer the
        user a choice between.
        """
        fill_prompt = build_fill_prompt(prompt)
        inverted_mask = invert_selection_mask(selection_mask_bytes)

        width, height = image_size(original_bytes)
        target_size = nearest_supported_size(width, height, SUPPORTED_FILL_SIZES)
        crop_box: tuple[int, int, int, int] | None = None
        if (width, height) != target_size:
            work_image, work_mask, crop_box = letterbox_to_size(original_bytes, inverted_mask, target_size)
        else:
            work_image, work_mask = original_bytes, inverted_mask

        size_str = f"{target_size[0]}x{target_size[1]}"
        try:
            raw_results = VisualAgent(self._visual_config).fill_region(
                work_image, work_mask, fill_prompt, n, size=size_str
            )
        except VisualAgentError as exc:
            raise ImageEditAgentError(str(exc)) from exc

        finals: list[bytes] = []
        for raw in raw_results:
            candidate = crop_back(raw, crop_box) if crop_box is not None else raw
            finals.append(composite_fill(original_bytes, candidate, selection_mask_bytes))
        return finals

    def _match_asset(self, prompt: str, candidate_assets: list[dict]) -> dict | None:
        """Fast, free, zero-ambiguity check first (the asset's exact name
        verbatim in the prompt); only if that doesn't fire, a small LLM call
        that also weighs each asset's description, so a natural phrasing
        ("add our Microsoft partner badge") still resolves correctly - told
        to prefer no match when unsure, so a vague/unrelated prompt still
        falls through to normal sticker generation."""
        prompt_lower = prompt.lower()
        for asset in candidate_assets:
            name_lower = (asset.get("name") or "").strip().lower()
            if name_lower and name_lower in prompt_lower:
                return asset

        if not candidate_assets:
            return None
        try:
            matched_id = find_matching_asset_id(self._text_config, prompt, candidate_assets)
        except AssetMatchError:
            logger.exception("Asset-match model call failed; treating the prompt as describing something new")
            return None
        if matched_id is None:
            return None
        return next((a for a in candidate_assets if a["id"] == matched_id), None)
