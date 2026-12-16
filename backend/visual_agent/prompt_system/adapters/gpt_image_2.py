"""Adapter for gpt-image-2 on Azure Foundry (the deployment the classic Visual Agent already uses).

Model facts (Azure / OpenAI image docs, checked 2026-12-16):
- any size WIDTHxHEIGHT with both edges multiples of 16, long edge <= 3840, ratio <= 3:1,
  655,360 to 8,294,400 pixels;
- reference images go through images.edit (several files in one call); no negative-prompt parameter.
Prompt style: short labelled sections; gpt-image follows explicit structure and quoted text well.
"""
from __future__ import annotations

import base64
from pathlib import Path

from ..errors import PromptSystemError
from .base import ImageModelError, ModelAdapter, SizeChoice, bullet_list

_MIN_PIXELS, _MAX_PIXELS, _MAX_EDGE, _MAX_RATIO = 655_360, 8_294_400, 3840, 3.0


def _snap(value: float) -> int:
    return max(16, int(round(value / 16)) * 16)


class GptImage2Adapter(ModelAdapter):
    name = "gpt-image-2"
    version = "1.0.0"
    max_references = 16

    def choose_size(self, width: int, height: int) -> SizeChoice:
        ratio = max(width, height) / min(width, height)
        if ratio > _MAX_RATIO:
            raise PromptSystemError(f"{self.name} cannot make a {width}x{height} image (ratio above 3:1)")
        scale = 1.0
        if max(width, height) * scale > _MAX_EDGE:
            scale = _MAX_EDGE / max(width, height)
        if width * height * scale * scale > _MAX_PIXELS:
            scale = (_MAX_PIXELS / (width * height)) ** 0.5
        if width * height * scale * scale < _MIN_PIXELS:
            scale = (_MIN_PIXELS / (width * height)) ** 0.5
        w, h = _snap(width * scale), _snap(height * scale)
        adjusted = (w, h) != (width, height)
        note = f"{width}x{height} changed to {w}x{h} to meet {self.name} size rules" if adjusted else "layout size used as is"
        return SizeChoice(w, h, adjusted, note)

    def render(self, s: dict) -> str:
        parts = [s["intro"], "STYLE\n" + s["style"], "CANVAS AND LAYOUT\n" + s["layout"],
                 "TEXT TO RENDER EXACTLY\n" + s["text"]]
        if s.get("art"):
            parts.append("HERO ART\n" + s["art"])
        parts += ["ATTACHED FILES\n" + s["references"], "RULES\n" + bullet_list(s["rules"]),
                  "DO NOT INCLUDE\n" + bullet_list(s["negative"])]
        return "\n\n".join(parts)

    def describe_request(self, size: SizeChoice, reference_count: int) -> dict:
        return {
            "api": "images.edit" if reference_count else "images.generate",
            "size": f"{size.width}x{size.height}",
            "quality": "high",
            "n": 1,
            "output_format": "png",
            "size_control": "exact",
            "deployment_env": "AZURE_OPENAI_IMAGE_DEPLOYMENT",
        }

    def generate(self, prompt_text: str, size: SizeChoice, reference_files: list[Path]) -> bytes:
        from openai import APIError, OpenAI

        from visual_agent.config import load_visual_config

        config = load_visual_config()
        if not config.endpoint or not config.api_key or not config.image_deployment:
            raise ImageModelError("gpt-image-2 is not configured: set AZURE_OPENAI_IMAGE_ENDPOINT, "
                                  "AZURE_OPENAI_IMAGE_API_KEY and AZURE_OPENAI_IMAGE_DEPLOYMENT")
        client = OpenAI(base_url=config.endpoint, api_key=config.api_key)
        common = dict(model=config.image_deployment, prompt=prompt_text, n=1, size=f"{size.width}x{size.height}",
                      quality="high")
        handles = [open(p, "rb") for p in reference_files]
        try:
            if handles:
                result = client.images.edit(image=handles, **common)
            else:
                result = client.images.generate(**common)
        except APIError as exc:
            raise ImageModelError(f"{self.name} call failed: {exc}") from exc
        finally:
            for h in handles:
                h.close()
        if not result.data or not result.data[0].b64_json:
            raise ImageModelError(f"{self.name} returned no image data")
        return base64.b64decode(result.data[0].b64_json)


ADAPTER = GptImage2Adapter()
