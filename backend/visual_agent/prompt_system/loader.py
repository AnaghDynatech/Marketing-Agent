"""Reads the versioned JSON parts of the prompt system: brand.json, rules.json and layouts/<layout>.json.

Each call returns a fresh dict (parsed from cached file text), so a caller can never change the shared data.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from .errors import PromptSystemError

PACKAGE_DIR = Path(__file__).resolve().parent
LAYOUT_DIR = PACKAGE_DIR / "layouts"

# Every layout the builder knows, in the order the docs list them.
LAYOUTS = (
    "headline_boxes",
    "carousel_cover",
    "carousel_content",
    "carousel_closing",
    "one_pager",
    "event_or_webinar",
)


@lru_cache(maxsize=None)
def _text(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise PromptSystemError(f"prompt system file is missing: {Path(path).name}") from exc


def _json(path: Path) -> dict:
    return json.loads(_text(str(path)))


def load_brand() -> dict:
    return _json(PACKAGE_DIR / "brand.json")


def load_rules() -> dict:
    return _json(PACKAGE_DIR / "rules.json")


def load_layout(name: str) -> dict:
    if name not in LAYOUTS:
        raise PromptSystemError(f"unknown layout {name!r}; known layouts: {', '.join(LAYOUTS)}")
    return _json(LAYOUT_DIR / f"{name}.json")
