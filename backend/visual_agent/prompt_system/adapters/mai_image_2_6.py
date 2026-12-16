"""Adapter for MAI-Image-2.6 (Preview) on Azure Foundry.

Model facts (Microsoft Learn "use Foundry Models MAI image", checked 2026-12-16):
- generations: POST {endpoint}/mai/v1/images/generations with width/height (each >= 768,
  width x height <= 2,359,296);
- edits (reference images): POST {endpoint}/mai/v1/images/edits, multipart, up to 5 JPEG/PNG images, and NO
  width/height parameter - the output size is the model's choice, so the check hook verifies it afterwards;
- auth header `api-key`; no negative-prompt parameter.
auto_aspect_ratio and web_grounding are sent as false: the layout fixes the shape, and prompt text must not be
sent to a web search.
Prompt style: plain prose paragraphs (MAI is tuned on natural-language descriptions).
"""
from __future__ import annotations

import base64
import os
from pathlib import Path

from ..errors import PromptSystemError
from .base import ImageModelError, ModelAdapter, SizeChoice

_MIN_EDGE, _MAX_PIXELS = 768, 2_359_296


class MaiImage26Adapter(ModelAdapter):
    name = "MAI-Image-2.6"
    version = "1.0.0"
    max_references = 5

    def choose_size(self, width: int, height: int) -> SizeChoice:
        scale = 1.0
        if width * height > _MAX_PIXELS:
            scale = (_MAX_PIXELS / (width * height)) ** 0.5
        if min(width, height) * scale < _MIN_EDGE:
            scale = _MIN_EDGE / min(width, height)
        w, h = int(width * scale), int(height * scale)
        if w * h > _MAX_PIXELS:
            raise PromptSystemError(f"{self.name} cannot make a {width}x{height} image within its pixel limits")
        adjusted = (w, h) != (width, height)
        note = f"{width}x{height} changed to {w}x{h} to meet {self.name} size rules" if adjusted else "layout size used as is"
        return SizeChoice(w, h, adjusted, note)

    def render(self, s: dict) -> str:
        parts = [s["intro"], "Style. " + s["style"], "Layout. " + s["layout"], "Text, written exactly as quoted. " + s["text"]]
        if s.get("art"):
            parts.append("Hero art. " + s["art"])
        parts += ["Attached images. " + s["references"], "Rules. " + " ".join(s["rules"]),
                  "Avoid: " + "; ".join(s["negative"]) + "."]
        return "\n\n".join(parts)

    def describe_request(self, size: SizeChoice, reference_count: int) -> dict:
        request = {
            "api": "POST /mai/v1/images/edits" if reference_count else "POST /mai/v1/images/generations",
            "auto_aspect_ratio": False,
            "web_grounding": False,
            "deployment_env": "AZURE_MAI_IMAGE_DEPLOYMENT",
        }
        if reference_count:
            request["size_control"] = "none: the edits endpoint has no width/height; the size is checked after generation"
        else:
            request.update(width=size.width, height=size.height, size_control="exact")
        return request

    def generate(self, prompt_text: str, size: SizeChoice, reference_files: list[Path]) -> bytes:
        import httpx  # already installed with the openai package

        endpoint = (os.getenv("AZURE_MAI_IMAGE_ENDPOINT") or "").rstrip("/")
        key, deployment = os.getenv("AZURE_MAI_IMAGE_API_KEY") or "", os.getenv("AZURE_MAI_IMAGE_DEPLOYMENT") or ""
        if not endpoint or not key or not deployment:
            raise ImageModelError("MAI-Image-2.6 is not configured: set AZURE_MAI_IMAGE_ENDPOINT, "
                                  "AZURE_MAI_IMAGE_API_KEY and AZURE_MAI_IMAGE_DEPLOYMENT")
        fields = {"model": deployment, "prompt": prompt_text, "auto_aspect_ratio": "false", "web_grounding": "false"}
        try:
            if reference_files:
                files = [("image", (p.name, p.read_bytes(), "image/png" if p.suffix.lower() == ".png" else "image/jpeg"))
                         for p in reference_files]
                response = httpx.post(f"{endpoint}/mai/v1/images/edits", headers={"api-key": key}, data=fields,
                                      files=files, timeout=300)
            else:
                body = {**fields, "width": size.width, "height": size.height, "auto_aspect_ratio": False,
                        "web_grounding": False}
                response = httpx.post(f"{endpoint}/mai/v1/images/generations", headers={"api-key": key}, json=body,
                                      timeout=300)
            response.raise_for_status()
            data = response.json().get("data") or []
        except (httpx.HTTPError, ValueError) as exc:
            raise ImageModelError(f"{self.name} call failed: {type(exc).__name__}") from exc
        if not data or not data[0].get("b64_json"):
            raise ImageModelError(f"{self.name} returned no image data")
        return base64.b64decode(data[0]["b64_json"])


ADAPTER = MaiImage26Adapter()
