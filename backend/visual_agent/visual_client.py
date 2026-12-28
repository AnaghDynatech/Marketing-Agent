"""The Visual agent: calls an actual image-generation model with the Image
Prompt agent's brief and returns the raw PNG bytes.

Uses the OpenAI SDK's `images.generate` call (not `responses.create` - that's
a text-completion API and cannot produce pixels), per the real deployment
the user confirmed supports it (e.g. "gpt-image-2").

Brand reference images (the architecture doc's "up to 5 brand reference
images") are NOT fed to the model here: `images.generate` is a pure
text-to-image call with no image input, so a brand logo can only be
mentioned by name in the brief, not actually shown to the model. Real image
compositing with a reference logo would need an edit/image-input-capable
endpoint - flagged as a known limitation, not silently faked.
"""
from __future__ import annotations

import base64
import io
import logging

from openai import APIError, OpenAI

from content_agent import usage as usage_log

from .compositor import has_real_transparency, is_blank_image, region_is_blank, remove_background_naive
from .config import VisualConfig

logger = logging.getLogger(__name__)

# The two sizes this deployment is expected to accept for an edit call,
# alongside the square default - kept here (not hardcoded inline in
# fill_region) so compositor.nearest_supported_size has one source to pick
# from. Not independently confirmed against the live deployment (see
# report); square is the one size this app has verified end to end.
SUPPORTED_FILL_SIZES: list[tuple[int, int]] = [(1024, 1024), (1024, 1536), (1536, 1024)]


def build_fill_prompt(user_prompt: str) -> str:
    """Pure, testable prompt wrapper for fill mode - no LLM rewrite step.
    Fill mode already gives the model the real picture and a mask, so it
    only needs a short literal instruction, unlike sticker mode's Edit
    Prompt agent (which has to describe an entire scene from scratch)."""
    user_prompt = (user_prompt or "").strip()
    if not user_prompt:
        return (
            "Remove whatever is in the masked area and fill it naturally with the "
            "surrounding background."
        )
    return (
        f"Edit only the transparent masked area of the image: {user_prompt}. Match the "
        "surrounding style, lighting, colours, perspective and texture. Keep everything "
        "outside the area unchanged. Do not add text unless asked. Do not leave a border "
        "or edge."
    )


class VisualAgentError(Exception):
    pass


class VisualAgent:
    def __init__(self, config: VisualConfig):
        if not config.endpoint or not config.api_key or not config.image_deployment:
            raise VisualAgentError(
                "Visual (image) model is not configured: set AZURE_OPENAI_IMAGE_ENDPOINT, "
                "AZURE_OPENAI_IMAGE_API_KEY and AZURE_OPENAI_IMAGE_DEPLOYMENT - see "
                "backend/.env.example."
            )
        self._config = config
        self._client = OpenAI(base_url=config.endpoint, api_key=config.api_key)

    def generate_image(self, brief: str, size: str | None = None) -> bytes:
        """`size` ("1024x1536") overrides the configured default: a post's picture is asked for in the shape of its
        frame (visual_agent/post_design.py)."""
        try:
            result = self._client.images.generate(
                model=self._config.image_deployment,
                prompt=brief,
                n=1,
                size=size or self._config.image_size,
            )
        except APIError as exc:
            raise VisualAgentError(f"image generation failed: {exc}") from exc
        usage_log.record(result, "image", self._config.image_deployment)

        if not result.data or not result.data[0].b64_json:
            raise VisualAgentError("image model returned no image data")

        try:
            return base64.b64decode(result.data[0].b64_json)
        except (ValueError, TypeError) as exc:
            raise VisualAgentError(f"image model returned undecodable image data: {exc}") from exc

    def generate_sticker(self, prompt: str) -> bytes:
        """Canvas-driven "add something to the picture": generates a single
        isolated object/icon/text as its OWN standalone image with a real
        transparent background (`background="transparent"` - confirmed live
        against this deployment to return genuine alpha, not a flattened
        checkerboard), instead of asking the model to paint directly into
        the real picture. The caller places it with plain Pillow compositing
        (see visual_agent.compositor.paste_sticker_bytes), the same
        zero-hallucination-risk placement every brand asset already gets.

        This replaced an earlier masked images.edit() approach: asking the
        model to blend new content directly into the existing picture was
        unreliable on this deployment - it would often generate a
        photorealistic result with its own black studio backdrop that
        clashed with the picture's actual illustration style, impossible to
        fix with better masking since the mismatch was in the model's
        chosen content/style, not pixels outside a selection.

        `background="transparent"` was also confirmed live to be
        non-deterministic: the SAME request can come back with genuine alpha
        one time and a fully opaque square the next. Every result is
        validated (has_real_transparency) before being trusted; a bad result
        is retried once, and if the retry is also opaque, falls back to a
        simple background-removal heuristic rather than ever handing back
        (or pasting) a solid square.
        """

        def _generate_once() -> bytes:
            try:
                result = self._client.images.generate(
                    model=self._config.image_deployment,
                    prompt=prompt,
                    background="transparent",
                    n=1,
                    size=self._config.image_size,
                )
            except APIError as exc:
                raise VisualAgentError(f"sticker generation failed: {exc}") from exc

            if not result.data or not result.data[0].b64_json:
                raise VisualAgentError("image model returned no image data")
            try:
                return base64.b64decode(result.data[0].b64_json)
            except (ValueError, TypeError) as exc:
                raise VisualAgentError(f"image model returned undecodable image data: {exc}") from exc

        decoded = _generate_once()
        if has_real_transparency(decoded):
            return decoded

        logger.warning("generate_sticker returned no real transparency; retrying once")
        decoded = _generate_once()
        if has_real_transparency(decoded):
            return decoded

        logger.warning(
            "generate_sticker still has no real transparency after a retry; "
            "falling back to background-removal"
        )
        fallback = remove_background_naive(decoded)
        if not has_real_transparency(fallback):
            raise VisualAgentError(
                "The image model did not return a transparent sticker after a retry, and the "
                "background-removal fallback could not produce usable transparency either."
            )
        return fallback

    def fill_region(
        self, image_bytes: bytes, inverted_mask_bytes: bytes, prompt: str, n: int, size: str | None = None
    ) -> list[bytes]:
        """Fill mode: a real images.edit call that sees the original image
        and the (already-inverted, transparent-means-edit) mask, and blends
        a change directly into it - as opposed to generate_sticker, which
        has no awareness of the original image at all. `inverted_mask_bytes`
        must already be in images.edit's own polarity (see
        compositor.invert_selection_mask); this method does not flip it.

        `size` overrides the configured default - the caller (ImageEditAgent)
        may need to request a size this image's own dimensions were mapped
        to (see compositor.nearest_supported_size), not necessarily the
        globally configured one.

        Returns up to `n` candidate results, each validated to not be a
        blank/solid-color image (see compositor.is_blank_image) - a
        degenerate result is dropped, never silently returned or pasted.
        Raises VisualAgentError if every candidate came back degenerate.
        """
        n = max(1, min(n, self._config.fill_n_max))
        target_size = size or self._config.image_size

        def _edit_call(use_input_fidelity: bool):
            image_buf = io.BytesIO(image_bytes)
            image_buf.name = "image.png"
            mask_buf = io.BytesIO(inverted_mask_bytes)
            mask_buf.name = "mask.png"
            kwargs: dict = dict(
                model=self._config.image_deployment,
                image=image_buf,
                mask=mask_buf,
                prompt=prompt,
                n=n,
                size=target_size,
            )
            if use_input_fidelity:
                kwargs["input_fidelity"] = "high"
            return self._client.images.edit(**kwargs)

        want_fidelity = self._config.fill_input_fidelity
        try:
            result = _edit_call(want_fidelity)
        except APIError as exc:
            if want_fidelity:
                logger.warning("images.edit rejected input_fidelity='high' (%s); retrying without it", exc)
                try:
                    result = _edit_call(False)
                except APIError as retry_exc:
                    raise VisualAgentError(self._describe_edit_error(retry_exc)) from retry_exc
            else:
                raise VisualAgentError(self._describe_edit_error(exc)) from exc

        if not result.data:
            raise VisualAgentError("image model returned no image data")

        outputs: list[bytes] = []
        for item in result.data:
            if not item.b64_json:
                continue
            try:
                decoded = base64.b64decode(item.b64_json)
            except (ValueError, TypeError):
                continue
            if is_blank_image(decoded) or region_is_blank(decoded, inverted_mask_bytes, transparent_means_edit=True):
                # The second check is the one that matters in practice -
                # confirmed live that this deployment can return a solid
                # black patch confined to just the edited region while the
                # rest of the picture is completely normal, which a
                # whole-image blank check alone would never catch.
                logger.warning("Dropping a fill result that's blank/solid-color within the edited region")
                continue
            outputs.append(decoded)

        if not outputs:
            raise VisualAgentError("image model returned only blank/solid-color results")
        return outputs

    @staticmethod
    def _describe_edit_error(exc: APIError) -> str:
        status = getattr(exc, "status_code", None)
        message = str(exc)
        lowered = message.lower()
        if "content" in lowered and ("filter" in lowered or "polic" in lowered or "safety" in lowered):
            return f"The request was blocked by content safety filtering: {message}"
        if status == 404 or "api-version" in lowered or "not found" in lowered:
            return f"This image deployment does not support image edits (check the model/api version): {message}"
        if "timeout" in lowered or "timed out" in lowered:
            return f"The image model timed out: {message}"
        return f"image fill failed: {message}"
