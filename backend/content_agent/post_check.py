"""Checking a saved post version (the Assistant's check_post tool, backend/agent/tools/posts.py).

The same rules the Content Agent applies while it writes a post (llm_client.ContentLLM.generate_versions), run again
on what is saved now, so edits are checked too, plus what the generator recorded about its sources (lines it could
not find in them, a source page it could not read). The findings are grouped by what can fix them: the caption and
hashtags (an AI edit, new hashtags), the text on the image (an AI edit leaves it as it is; a fresh version writes it
again), the sources, and the image itself. The picture brief (visual_direction) is not checked: it only guides the
image step, and nobody sees or edits it. Pure functions: the caller reads the version from the database.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from . import citations as cites
from . import validation
from .llm_client import (
    DEFAULT_LAYOUT,
    LAYOUTS,
    check_caption_house,
    check_graphic,
    check_hashtags,
    closing_problems,
    copied_example_problems,
    graphic_text,
    hook_problems,
    plain_language_problems,
)
from .rules import DEFAULT_RULES, ContentRules

MAX_UNCONFIRMED_SHOWN = 5
NO_IMAGE = "no image yet: it is made on the Content page (Generate image)"
# How closing_problems and copied_example_problems name the image's footer line (the rest is about the caption).
FOOTER = "the footer (cta_line)"


@dataclass
class Findings:
    """What the check found in one version, grouped by what can fix it."""

    caption: list[str] = field(default_factory=list)  # the caption and hashtags: an AI edit or new hashtags fix these
    image_text: list[str] = field(default_factory=list)  # the text on the image: an AI edit leaves it as it is
    sources: list[str] = field(default_factory=list)  # lines not found in, or not confirmed by, a source
    no_image: bool = False

    def lines(self) -> list[str]:
        """Every finding in one list, the missing image last."""
        return [*self.caption, *self.image_text, *self.sources, *([NO_IMAGE] if self.no_image else [])]


def findings(
    *,
    caption: str,
    hashtags: list[str] | None,
    graphic: dict[str, Any] | None,
    layout: str | None,
    missing_info: list | None,
    topic_name: str,
    grounding_warning: bool,
    unsupported_snippets: list | None,
    source_status: str | None,
    citations: list[dict[str, Any]] | None,
    has_image: bool,
    rules: ContentRules = DEFAULT_RULES,
) -> Findings:
    """Everything a reviewer would want fixed or checked, in plain short lines; nothing when the checks pass."""
    layout = layout if layout in LAYOUTS else DEFAULT_LAYOUT
    g = graphic if isinstance(graphic, dict) else {}
    caption = caption or ""
    # Developer words the topic's own name or the headline (the product) uses are allowed (as when writing).
    allowed = f"{topic_name} {g.get('headline') or ''}"

    found = Findings(no_image=not has_image)
    found.caption += check_caption_house(caption, layout, rules)
    found.caption += hook_problems(caption, str(g.get("headline") or ""), layout)
    for problem in closing_problems(caption, g) + copied_example_problems(caption, g):
        (found.image_text if problem.startswith(FOOTER) else found.caption).append(problem)
    found.caption += plain_language_problems(caption, "caption", allowed)
    if caption and not validation.check_hook_fold(caption):
        found.caption.append("hook does not fit within the fold")
    found.caption += check_hashtags(list(hashtags or []), rules)

    found.image_text += check_graphic(g, layout, missing_info or [], rules)
    found.image_text += plain_language_problems(graphic_text(g), "the graphic text", allowed)

    if grounding_warning or unsupported_snippets:
        lines = "; ".join(str(s) for s in (unsupported_snippets or [])[:MAX_UNCONFIRMED_SHOWN])
        found.sources.append("some lines were not found in the sources" + (f": {lines}" if lines else ""))
    unconfirmed = [c for c in citations or [] if c.get("status") == cites.UNCONFIRMED]
    in_caption = [c for c in unconfirmed if c.get("part") != cites.GRAPHIC]
    on_image = [c for c in unconfirmed if c.get("part") == cites.GRAPHIC]
    if in_caption:
        found.sources.append(_unconfirmed(in_caption, "caption line(s)"))
    if on_image:  # an AI edit keeps the image text, so these stay until a fresh version
        found.image_text.append(_unconfirmed(on_image, "line(s) on the image"))
    if source_status == "unreadable":
        found.sources.append("the main source's page could not be read, so the post rests on the topic's summary")

    for group in (found.caption, found.image_text, found.sources):
        group[:] = list(dict.fromkeys(group))  # the same line once
    return found


def _unconfirmed(lines: list[dict[str, Any]], what: str) -> str:
    shown = "; ".join(f"“{c.get('text', '')}”" for c in lines[:MAX_UNCONFIRMED_SHOWN])
    more = f" and {len(lines) - MAX_UNCONFIRMED_SHOWN} more" if len(lines) > MAX_UNCONFIRMED_SHOWN else ""
    return f"{len(lines)} {what} not confirmed by a source: {shown}{more}"
