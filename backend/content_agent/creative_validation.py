"""Pure-function checks for the Content Agent's new `creative` block and the
house caption rules. No API calls, so they are unit-tested directly.

Every limit below comes from measuring the 207 marketing files (see the
comments on each constant). They are checks for a human-readable warning or a
single retry - never a reason to silently rewrite the model's text.
"""
from __future__ import annotations

import re
from typing import Any

# --- caption (25 marketing captions: 122-926 chars, median ~530; 3-6 paragraphs; 3-6 hashtags) ---
CAPTION_TARGET_MIN = 350          # product / insight posts
CAPTION_EVENT_MIN = 120           # event and webinar captions can be short (one is ~100 chars) ...
CAPTION_TARGET_MAX = 700
CAPTION_SOFT_MAX = 900
CAPTION_MIN_PARAGRAPHS = 3
CAPTION_EVENT_MIN_PARAGRAPHS = 2
CAPTION_EVENT_MAX_PARAGRAPHS = 8   # ... or long and list-like (up to ~970 chars, 11 lines)
CAPTION_EVENT_SOFT_MAX = 1000
CAPTION_MAX_PARAGRAPHS = 5
HASHTAG_MIN = 3
HASHTAG_MAX = 5

# --- carousel (62 carousels: median 7 slides, newest style 6; slide title median 7 words, body median 31) ---
CAROUSEL_MIN_PANELS = 6
CAROUSEL_MAX_PANELS = 8
CAROUSEL_COVER_TITLE_MAX_WORDS = 10
CAROUSEL_COVER_BODY_MAX_WORDS = 20
CAROUSEL_TITLE_MAX_WORDS = 10
CAROUSEL_BODY_MAX_WORDS = 50
CAROUSEL_ITEMS_MAX = 4
CAROUSEL_ITEM_MAX_WORDS = 14

# --- one-pager (median ~195 words, 3-5 sections) ---
ONE_PAGER_MIN_PANELS = 3
ONE_PAGER_MAX_PANELS = 5
ONE_PAGER_HEADLINE_MAX_WORDS = 14
ONE_PAGER_SUBHEAD_MAX_WORDS = 22
ONE_PAGER_TOTAL_MAX_WORDS = 260
ONE_PAGER_ITEM_MAX_WORDS = 18

# --- single image ---
SINGLE_HEADLINE_MAX_WORDS = 14
SINGLE_POINT_MAX_WORDS = 6
SINGLE_BOTTOM_LINE_MAX_WORDS = 20

# --- event / webinar ---
EVENT_MAX_PANELS = 8

_EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF☀-➿️]")
# Event and webinar captions in the files use a few functional markers for dates, places,
# links and times (calendar, pin, link, clock faces, microphone, pointing-down) - up to four.
_FUNCTIONAL_MARKERS = {"\U0001F4C5", "\U0001F4CD", "\U0001F517", "\U0001F399", "\U0001F447"} | {
    chr(c) for c in range(0x1F550, 0x1F568)
}
EVENT_MAX_MARKERS = 4
_HOOK_RE = re.compile(r"[.!?]")
_BANNED_PHRASES = [
    r"\bthis (blog|post|article|video) (introduces|highlights|discusses|explains|covers)\b",
    r"\b(learn|explore|watch) how\b",
    r"\bgame-?changer\b",
    r"\brevolutionary\b",
    r"\bcutting-edge\b",
    r"\bDynatech Consultancy\b",
]
_BANNED_RE = re.compile("|".join(_BANNED_PHRASES), re.IGNORECASE)
_EVENT_FORMATS = {"webinar_promo", "event_poster"}


def words(text: str) -> int:
    return len((text or "").split())


def creative_text(creative: dict[str, Any]) -> str:
    """All the text that appears on the graphic, joined (used for word counts)."""
    parts = [creative.get("headline", ""), creative.get("subheadline", "")]
    for p in creative.get("panels", []) or []:
        parts.append(p.get("title", ""))
        parts.append(p.get("body", ""))
        for it in p.get("items", []) or []:
            parts.append(it.get("lead", ""))
            parts.append(it.get("text", ""))
    parts.append(creative.get("cta_line", ""))
    return "\n".join(x for x in parts if x)


def image_text_from(creative: dict[str, Any]) -> str:
    """Backwards-compatible `image_text` (headline + subheadline) for code that
    still expects the old single field."""
    head = (creative.get("headline") or "").strip()
    sub = (creative.get("subheadline") or "").strip()
    return f"{head}\n{sub}".strip() if sub else head


def _role_count(panels: list[dict], role: str) -> int:
    return sum(1 for p in panels if p.get("role") == role)


def check_creative(creative: dict[str, Any], format_name: str) -> list[str]:
    """Returns human-readable problems (empty list = fine)."""
    problems: list[str] = []
    if not isinstance(creative, dict):
        return ["creative is missing"]
    panels = creative.get("panels") or []
    headline = (creative.get("headline") or "").strip()
    if not headline:
        problems.append("creative.headline is empty")

    if format_name == "carousel":
        n = len(panels)
        if not (CAROUSEL_MIN_PANELS <= n <= CAROUSEL_MAX_PANELS):
            problems.append(f"carousel has {n} panels; it needs {CAROUSEL_MIN_PANELS} to {CAROUSEL_MAX_PANELS}")
        if panels and panels[0].get("role") != "cover":
            problems.append("the first carousel panel must have role 'cover'")
        if panels and panels[-1].get("role") != "cta":
            problems.append("the last carousel panel must have role 'cta'")
        if _role_count(panels, "cover") != 1 or _role_count(panels, "cta") != 1:
            problems.append("a carousel needs exactly one 'cover' and one 'cta' panel")
        titles = [(p.get("title") or "").strip().lower() for p in panels]
        if len(set(titles)) != len(titles):
            problems.append("two carousel panels have the same title")
        for i, p in enumerate(panels, 1):
            role = p.get("role")
            if role == "cover":
                if words(p.get("title", "")) > CAROUSEL_COVER_TITLE_MAX_WORDS:
                    problems.append(f"panel {i} (cover) title is over {CAROUSEL_COVER_TITLE_MAX_WORDS} words")
                if words(p.get("body", "")) > CAROUSEL_COVER_BODY_MAX_WORDS:
                    problems.append(f"panel {i} (cover) body is over {CAROUSEL_COVER_BODY_MAX_WORDS} words")
            else:
                if words(p.get("title", "")) > CAROUSEL_TITLE_MAX_WORDS:
                    problems.append(f"panel {i} title is over {CAROUSEL_TITLE_MAX_WORDS} words")
                if words(p.get("body", "")) > CAROUSEL_BODY_MAX_WORDS:
                    problems.append(f"panel {i} body is over {CAROUSEL_BODY_MAX_WORDS} words")
            items = p.get("items") or []
            if len(items) > CAROUSEL_ITEMS_MAX:
                problems.append(f"panel {i} has {len(items)} items; the limit is {CAROUSEL_ITEMS_MAX}")
            for it in items:
                if words(it.get("text", "")) > CAROUSEL_ITEM_MAX_WORDS:
                    problems.append(f"panel {i} has an item over {CAROUSEL_ITEM_MAX_WORDS} words")
                    break

    elif format_name == "one_pager":
        n = len(panels)
        if not (ONE_PAGER_MIN_PANELS <= n <= ONE_PAGER_MAX_PANELS):
            problems.append(f"one-pager has {n} panels; it needs {ONE_PAGER_MIN_PANELS} to {ONE_PAGER_MAX_PANELS}")
        if words(headline) > ONE_PAGER_HEADLINE_MAX_WORDS:
            problems.append(f"headline is over {ONE_PAGER_HEADLINE_MAX_WORDS} words")
        if words(creative.get("subheadline", "")) > ONE_PAGER_SUBHEAD_MAX_WORDS:
            problems.append(f"subheadline is over {ONE_PAGER_SUBHEAD_MAX_WORDS} words")
        total = words(creative_text(creative))
        if total > ONE_PAGER_TOTAL_MAX_WORDS:
            problems.append(f"the one-pager has {total} words; the limit is {ONE_PAGER_TOTAL_MAX_WORDS}")
        for i, p in enumerate(panels, 1):
            for it in p.get("items") or []:
                if words(it.get("text", "")) > ONE_PAGER_ITEM_MAX_WORDS:
                    problems.append(f"panel {i} has an item over {ONE_PAGER_ITEM_MAX_WORDS} words")
                    break

    elif format_name == "single_image":
        if words(headline) > SINGLE_HEADLINE_MAX_WORDS:
            problems.append(f"headline is over {SINGLE_HEADLINE_MAX_WORDS} words")
        pts = [p for p in panels if p.get("role") == "point"]
        bl = [p for p in panels if p.get("role") == "bottom_line"]
        if len(pts) != 3:
            problems.append(f"a single image needs exactly 3 'point' panels, got {len(pts)}")
        if len(bl) != 1:
            problems.append(f"a single image needs exactly 1 'bottom_line' panel, got {len(bl)}")
        for p in pts:
            if words(p.get("title", "")) > SINGLE_POINT_MAX_WORDS:
                problems.append(f"a point label is over {SINGLE_POINT_MAX_WORDS} words")
                break
        for p in bl:
            if words(p.get("body", "")) > SINGLE_BOTTOM_LINE_MAX_WORDS:
                problems.append(f"the bottom line is over {SINGLE_BOTTOM_LINE_MAX_WORDS} words")

    elif format_name in _EVENT_FORMATS:
        if len(panels) > EVENT_MAX_PANELS:
            problems.append(f"{format_name} has {len(panels)} panels; the limit is {EVENT_MAX_PANELS}")
        if not any(p.get("role") == "eyebrow" for p in panels):
            problems.append("an eyebrow panel is required")

    all_text = creative_text(creative)
    if _EMOJI_RE.search(all_text):
        problems.append("the graphic text contains an emoji")
    if re.search(r"@|www\.|https?://", all_text):
        problems.append("the graphic text contains an email or web address; the code adds the contact block")
    return problems


def check_caption(caption: str, format_name: str) -> list[str]:
    """House caption rules measured from the marketing captions."""
    problems: list[str] = []
    text = (caption or "").strip()
    n = len(text)
    is_event = format_name in _EVENT_FORMATS
    min_chars = CAPTION_EVENT_MIN if is_event else CAPTION_TARGET_MIN
    min_paras = CAPTION_EVENT_MIN_PARAGRAPHS if is_event else CAPTION_MIN_PARAGRAPHS
    max_paras = CAPTION_EVENT_MAX_PARAGRAPHS if is_event else CAPTION_MAX_PARAGRAPHS
    soft_max = CAPTION_EVENT_SOFT_MAX if is_event else CAPTION_SOFT_MAX
    paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    if n < min_chars:
        problems.append(f"caption is {n} characters; aim for {min_chars} to {CAPTION_TARGET_MAX}")
    if n > soft_max:
        problems.append(f"caption is {n} characters; keep it under {soft_max}")
    if not (min_paras <= len(paras) <= max_paras):
        problems.append(f"caption has {len(paras)} paragraphs; use {min_paras} to {max_paras} separated by blank lines")
    if _BANNED_RE.search(text):
        problems.append("caption uses a banned phrase (summary-style opener, 'Learn/Explore/Watch how', hype word or wrong company name)")
    emojis = _EMOJI_RE.findall(text)
    if format_name in _EVENT_FORMATS:
        bad = [e for e in emojis if e not in _FUNCTIONAL_MARKERS]
        if bad or len(emojis) > EVENT_MAX_MARKERS:
            problems.append(
                f"event and webinar captions may use at most {EVENT_MAX_MARKERS} functional markers "
                "(calendar, pin, link, clock) and no other emoji"
            )
    elif emojis:
        problems.append("caption contains an emoji; product and insight captions use none")
    if re.search(r"https?://|www\.", text):
        problems.append("caption contains a link; the code appends the source link")
    if re.search(r"(?<!\w)#[A-Za-z]", text):
        problems.append("caption contains a hashtag; hashtags are returned separately")
    return problems


def check_hashtags(tags: list[str]) -> list[str]:
    if not (HASHTAG_MIN <= len(tags) <= HASHTAG_MAX):
        return [f"{len(tags)} hashtags; use {HASHTAG_MIN} to {HASHTAG_MAX}"]
    return []


def hook_of(caption: str) -> str:
    """First sentence of the caption, lower-cased (used to compare versions)."""
    text = (caption or "").strip()
    m = _HOOK_RE.search(text)
    return (text[: m.end()] if m else text).strip().lower()


def check_version_set(captions: list[str], creatives: list[dict[str, Any]]) -> list[str]:
    """Versions must differ: different hooks and different cover/headline."""
    problems: list[str] = []
    hooks = [hook_of(c) for c in captions]
    if len(set(hooks)) != len(hooks):
        problems.append("two versions open with the same first sentence; give each version a different hook")
    heads = [(c.get("headline") or "").strip().lower() for c in creatives]
    if len(set(heads)) != len(heads):
        problems.append("two versions have the same headline; make each headline different")
    return problems