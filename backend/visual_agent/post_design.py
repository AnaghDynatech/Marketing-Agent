"""Post designs (18 Dec 2026): the picture in its own frame and the text beside it - nothing ever covers the picture.

There is no single template. Each image gets one Design, a combination of:

- where the text sits (`zone`): the left, right, top or bottom of the image; the picture takes the other side;
- what the text sits on (`surface`): frosted glass over a soft blur of the picture, white, Cosmic Latte, or brand
  Indigo;
- the picture frame's shape (`shape`): "split" (runs off three edges, with a thin brand-colour stripe between it and
  the text), "tab" (runs off two edges, with one large rounded corner) or "card" (floats with a margin, two opposite
  corners rounded).

That gives 48 designs. choose_design picks one at random, preferring a zone, surface and shape that the post's other
versions do not use yet, so the versions of a post look different from each other (on a page that is not square, the
text sits along its longer side: zones_for).

The picture is asked for in the shape of its frame (DesignPlan.picture_size: on a square page portrait 2:3 beside the
text, landscape 3:2 above or below it), so it fills the frame with at most a few percent trimmed at its edges; a
picture that comes back another shape is shown whole in the frame, on a soft blur of itself (compose_background). The
text never overlaps the frame (18 Dec 2026: a text panel laid over the picture hid the edge of its subject).

The text area holds the logo (on a white plate on Indigo, as there is no light version of the logo), a short label
(the Content agent's eye-catcher, when it gave one), the headline in two colours (split_title), a short green bar,
the subheadline, up to three key points (key_points: the lead words of the one-pager's bullets), the call to action
as a button, and the contact line. Beside the picture they are stacked (logo at the top, button at the bottom, the
rest centred between them); above or below it they sit in two columns (logo and headline on the left, the rest on
the right).

Everything is measured before it is placed: the text is as large as the area allows (key points 28 px down to 20 px
on a 1024 px image, the headline 76 px down to 34 px), and only when it cannot fit at the smallest sizes is something
left out, from the part that does not fit: the contact line, then the subheadline, then key points from the last,
then the label (DesignPlan.left_out says what). A headline too long even then is made smaller than usual, and as a
last resort cut at the text area's edge - it never runs onto the picture. The page with its framed picture is the
version's background; every other part is a layer, so the canvas window can still move, resize or delete each one,
and render_layers draws them.
"""
from __future__ import annotations

import io
import math
import random
import re
import uuid
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageFilter, ImageOps

from . import compositor as cp
from . import styled_text as st
from .styled_text import BLUE, CREAM, DIVIDER, GREEN, INDIGO, INK, WHITE

ZONES = ("left", "right", "top", "bottom")
SURFACES = ("glass", "white", "cream", "indigo")
SHAPES = ("split", "tab", "card")


@dataclass(frozen=True)
class Design:
    zone: str
    surface: str
    shape: str

    @property
    def key(self) -> str:
        return f"{self.zone}-{self.surface}-{self.shape}"

    @classmethod
    def parse(cls, key) -> Design | None:
        parts = str(key or "").split("-")
        if len(parts) == 3 and parts[0] in ZONES and parts[1] in SURFACES and parts[2] in SHAPES:
            return cls(*parts)
        return None


DESIGNS = tuple(Design(z, s, f) for z in ZONES for s in SURFACES for f in SHAPES)


def zones_for(size: tuple[int, int] | None) -> tuple[str, ...]:
    """Where the text may sit on a page of this size: along its longer side, so the text area is not a thin strip
    (beside the picture on a wide page, above or below it on a tall one; anywhere on a square page)."""
    if size is not None and size[0] > 1.15 * size[1]:
        return ("left", "right")
    if size is not None and size[1] > 1.15 * size[0]:
        return ("top", "bottom")
    return ZONES


def choose_design(used: Iterable[str] = (), rng: random.Random | None = None,
                  size: tuple[int, int] | None = None) -> Design:
    """A design for a new image on a page of `size` (zones_for). `used`: the design keys of the post's other images.
    One not used yet is chosen, and among those, one whose zone, surface and shape the post has used least (each new
    to it, as far as possible); a tie is broken at random."""
    rng = rng or random.Random()
    seen = [d for d in (Design.parse(key) for key in used) if d is not None]
    fitting = [d for d in DESIGNS if d.zone in zones_for(size)]
    pool = [d for d in fitting if d.key not in {s.key for s in seen}] or fitting
    counts = Counter(part for d in seen for part in (("zone", d.zone), ("surface", d.surface), ("shape", d.shape)))

    def repeats(d: Design) -> int:
        return counts[("zone", d.zone)] + counts[("surface", d.surface)] + counts[("shape", d.shape)]

    fewest = min(repeats(d) for d in pool)
    return rng.choice([d for d in pool if repeats(d) == fewest])


# --- The colours of each surface -------------------------------------------------------------------------------------

@dataclass(frozen=True)
class _Theme:
    panel: str | None  # the colour the text sits on; None: frosted glass over a blur of the picture
    title: str
    title_accent: str  # the headline's first part
    text: str
    marker: str  # the squares before the key points
    bar: str  # the short bar under the headline
    stripe: str  # between the text and a split frame
    button: str
    button_text: str
    label: str
    label_text: str
    plate: bool  # the logo on a white plate (the logo is dark and there is no light version)


_LIGHT = dict(title=INDIGO, title_accent=BLUE, text=INK, marker=BLUE, bar=GREEN, stripe=BLUE, button=INDIGO,
              button_text=WHITE, label=GREEN, label_text=INDIGO, plate=False)
_THEMES = {
    "glass": _Theme(panel=None, **_LIGHT),
    "white": _Theme(panel=WHITE, **_LIGHT),
    "cream": _Theme(panel=CREAM, **_LIGHT),
    # Curious Blue on Indigo is 3.8:1, enough for the large headline only; small text on Indigo is white.
    "indigo": _Theme(panel=INDIGO, title=WHITE, title_accent=BLUE, text=WHITE, marker=GREEN, bar=GREEN,
                     stripe=GREEN, button=GREEN, button_text=INDIGO, label=WHITE, label_text=INDIGO, plate=True),
}


# --- What goes on the panel ------------------------------------------------------------------------------------------

_TITLE_BREAKS = (": ", ". ", " — ", " – ", " - ")
_TITLE_JOINERS = {"with", "for", "in", "on", "to", "across", "inside", "from"}
_LEAD_RE = re.compile(r"^(.{2,60}?):\s+\S")
_MAX_POINT_WORDS = 7


def split_title(headline: str) -> str:
    """The headline in two parts, one per paragraph, as Marketing's one-pagers set it: the product phrase, then the
    rest ("Phishing Detection for Power Pages: Safer Sites" -> "Phishing Detection for Power Pages" / "Safer Sites";
    with no colon or sentence break, before its first "for" / "with" / "in" ... that leaves two words on each side).
    Unchanged when it has no such place."""
    headline = " ".join(headline.split())
    for mark in _TITLE_BREAKS:
        if mark in headline:
            first, rest = headline.split(mark, 1)
            if len(first.split()) >= 2 and len(rest.split()) >= 1:
                return f"{first}{'.' if mark == '. ' else ''}\n{rest}"
    words = headline.split()
    for i in range(2, len(words) - 1):
        if words[i].lower() in _TITLE_JOINERS:
            return " ".join(words[:i]) + "\n" + " ".join(words[i:])
    return headline


def _s(value) -> str:
    return " ".join(str(value or "").split())


def _point(text: str) -> str:
    """A key point from a bullet: its lead words ("Always-on scanning: Public sites are checked..." -> "Always-on
    scanning"), or the bullet itself when it is short; "" when neither is short enough."""
    text = _s(text)
    lead = _LEAD_RE.match(text)
    if lead and len(lead[1].split()) <= _MAX_POINT_WORDS:
        return lead[1].strip()
    if text and len(text.split()) <= _MAX_POINT_WORDS:
        return text.rstrip(".")
    return ""


def key_points(graphic: dict | None, limit: int = 3) -> list[str]:
    """Up to `limit` short key points from a version's graphic: the one-pager's items, its last section first (Section
    2, how the product helps; Section 1 is often the challenges it solves), else box or slide titles, else its
    details."""
    g = graphic or {}
    candidates: list[str] = []
    for section in reversed(g.get("sections") or []):
        if isinstance(section, dict):
            candidates += [str(b) for b in section.get("bullets") or []]
    for key in ("boxes", "slides"):
        candidates += [str(item.get("title") or "") for item in g.get(key) or [] if isinstance(item, dict)]
    candidates += [str(d) for d in g.get("details") or []]
    out: list[str] = []
    for candidate in candidates:
        point = _point(candidate)
        if point and point.lower() not in {p.lower() for p in out}:
            out.append(point)
        if len(out) == limit:
            break
    return out


@dataclass(frozen=True)
class PostText:
    headline: str = ""
    subheadline: str = ""
    label: str = ""
    points: tuple[str, ...] = ()
    cta: str = ""
    contact: str = ""


def post_text(graphic: dict | None, image_text: str = "", label: str = "") -> PostText:
    """What the panel says: the headline and subheadline from the version's image_text (the Edit agent and a hand
    edit change image_text, never the graphic), else from its graphic; key points, call to action and contact line
    from the graphic; `label`: the eye-catcher, when the Content agent asked for one."""
    g = graphic or {}
    lines = [line.strip() for line in (image_text or "").split("\n") if line.strip()]
    return PostText(
        headline=_s(lines[0] if lines else g.get("headline")),
        subheadline=_s(lines[1] if len(lines) > 1 else g.get("subheadline")),
        label=_s(label),
        points=tuple(key_points(g)),
        cta=_s(g.get("cta_line")),
        contact=_s(g.get("contact")),
    )


def _drop(text: PostText, parts: set[str], two_columns: bool) -> tuple[PostText, str] | None:
    """The text with one thing less, taken from a part of the panel that does not fit ("stack", or the "left" or
    "right" column): the contact line, then the subheadline, then key points from the last, then the label. A text
    with a word too long for the width ("contact", "subheadline", "points", "label" in `parts`) goes first. None
    when that part has nothing left to take."""
    for item in ("contact", "subheadline", "label"):
        if item in parts and getattr(text, item):
            return replace(text, **{item: ""}), {"contact": "the contact line"}.get(item, f"the {item}")
    if "points" in parts and text.points:
        return replace(text, points=text.points[:-1]), f'the key point "{text.points[-1]}"'
    if two_columns:
        order = (["contact", "subheadline", "points"] if "right" in parts else []) + (
            ["label"] if "left" in parts else [])
    else:
        order = ["contact", "subheadline", "points", "label"]
    for item in order:
        if item == "points" and text.points:
            return replace(text, points=text.points[:-1]), f'the key point "{text.points[-1]}"'
        if item != "points" and getattr(text, item):
            return replace(text, **{item: ""}), {"contact": "the contact line"}.get(item, f"the {item}")
    return None


# --- The plan --------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class DesignPlan:
    design: Design
    layers: list[dict]  # z-order: the text panel, shapes, text, then the logo and assets
    frame: dict  # where the picture goes: x, y, width, height (fractions of the image), corners, radius
    picture_size: tuple[int, int]  # the picture to ask the image model for: the frame's shape
    size: tuple[int, int]
    body_size: int  # the key points' size used, px
    left_out: list[str] = field(default_factory=list)  # what did not fit at the smallest sizes, in the order taken


# Sizes in px on a 1024 px image (scaled with the image's shorter side). The headline stays clearly larger than the
# rest (_TITLE_TO_BODY); below 20 px the text is too small to read in the feed, so something is left out instead.
_BODY_SIZES = range(28, 19, -1)
_TITLE_SIZES = (76, 70, 64, 58, 52, 47, 42, 38, 34)
_TITLE_TO_BODY = 1.55
_LAST_TITLE, _LAST_BODY = 16, 12  # a headline too long for the smallest sizes is made smaller, down to these
_MAX_TITLE_LINES = 6
_INSET = 0.045  # a tab's or card's distance from the image edges it does not run off, share of the shorter side
_PAD = 0.052  # the text's distance from its area's edges, share of the shorter side
_RADIUS = {"split": 0.0, "tab": 0.085, "card": 0.05}
_STRIPE = 0.009
_TWO_COLUMN_RATIO = 1.6  # a text area at least this much wider than tall sets its text in two columns
# The picture side's share of the image width (beside the text) or height (above or below it): the frame takes the
# picture shape (_frame_length) that comes closest to the middle of this range, kept inside it, so the text keeps
# at least about a third.
_FRAME_SHARE = (0.56, 0.64)
PICTURE_SIZES = ((1024, 1536), (1024, 1024), (1536, 1024))  # what the image model makes: 2:3, square, 3:2
_MAX_TRIM = 0.12  # a picture this much off its frame's shape is shown whole instead of trimmed to fill the frame
_PAGE_BLUR = 0.035  # glass: the blur of the picture behind the text, share of the shorter side


def _two_columns(design: Design, inner: tuple[float, float]) -> bool:
    return design.zone in ("top", "bottom") and inner[0] >= _TWO_COLUMN_RATIO * inner[1]


def _frame_length(across: float, page: float) -> float:
    """The frame's length along the page (its width beside the text, its height above or below it) for a frame
    `across` long the other way: a picture shape's (2:3, square, 3:2) whose share of `page` is closest to the middle
    of _FRAME_SHARE, kept inside that range."""
    low, high = _FRAME_SHARE[0] * page, _FRAME_SHARE[1] * page
    middle = (low + high) / 2
    best = min((across * q for q in (2 / 3, 1.0, 3 / 2)), key=lambda length: abs(length - middle))
    return min(max(best, low), high)


def _layout_areas(design: Design, size: tuple[int, int]
                  ) -> tuple[tuple[float, float, float, float], list[str], tuple[float, float, float, float]]:
    """The picture frame (x, y, width, height in px) and its rounded corners, and the text area beside it."""
    w, h = size
    m = _INSET * min(w, h)
    inset = {"split": 0.0, "tab": m, "card": 2 * m}[design.shape]
    outer = m if design.shape == "card" else 0.0  # the frame's distance from the edge it sits against
    if design.zone in ("left", "right"):  # the picture beside the text: portrait on a square page
        fh = h - inset
        fw = _frame_length(fh, w)
        fx = w - outer - fw if design.zone == "left" else outer
        fy = outer
        text = (0.0, 0.0, fx, h) if design.zone == "left" else (fx + fw, 0.0, w - fx - fw, h)
        tab = "bl" if design.zone == "left" else "br"
    else:  # the picture above or below the text: landscape on a square page
        fw = w - inset
        fh = _frame_length(fw, h)
        fx = outer
        fy = h - outer - fh if design.zone == "top" else outer
        text = (0.0, 0.0, w, fy) if design.zone == "top" else (0.0, fy + fh, w, h - fy - fh)
        tab = "tr" if design.zone == "top" else "br"
    corners = {"split": [], "tab": [tab], "card": ["tl", "br"]}[design.shape]
    return (fx, fy, fw, fh), corners, text


def _picture_size(frame_w: float, frame_h: float) -> tuple[int, int]:
    """The picture size whose shape is closest to the frame's."""
    ratio = frame_w / frame_h
    return min(PICTURE_SIZES, key=lambda s: abs(math.log((s[0] / s[1]) / ratio)))


@dataclass
class _Block:
    height: float
    layers: list[dict]


def _offset(layers: list[dict], dx: float, dy: float) -> list[dict]:
    return [{**layer, "x": layer["x"] + dx, "y": layer["y"] + dy} for layer in layers]


def _column(parts: list[tuple[_Block | None, float]]) -> _Block | None:
    """Blocks one under another; each part's number is the space above it (ignored for the first)."""
    y, layers, placed = 0.0, [], False
    for block, gap in parts:
        if block is None:
            continue
        if placed:
            y += gap
        layers += _offset(block.layers, 0, y)
        y += block.height
        placed = True
    return _Block(y, layers) if placed else None


def _image_px(path: Path | None) -> tuple[int, int] | None:
    if path is None:
        return None
    try:
        img = cp._trim_transparent_edges(Image.open(path).convert("RGBA"))
    except (FileNotFoundError, OSError):
        return None
    return img.width, img.height


def _fit_box(px: tuple[int, int] | None, max_w: float, max_h: float, fallback: tuple[float, float]
             ) -> tuple[int, int]:
    """The size an image is drawn at: as large as fits (max_w, max_h), never larger than the file itself."""
    if px is None:
        return max(1, round(min(fallback[0], max_w))), max(1, round(min(fallback[1], max_h)))
    scale = min(1.0, max_w / px[0], max_h / px[1])
    return max(1, round(px[0] * scale)), max(1, round(px[1] * scale))


class _Builder:
    """Lays one attempt out in pixels; blocks hold pixel boxes from their own top-left corner."""

    def __init__(self, size: tuple[int, int], font: Path, theme: _Theme, body: int, title: int):
        self.w, self.h = size
        self.u = min(size) / 1024
        self.font = font
        self.theme = theme
        self.body = max(10, round(body * self.u))
        self.title_size = max(12, round(title * self.u))
        self.skipped: list[str] = []
        self.too_wide: set[str] = set()  # the styles of texts with a word wider than their box

    def px(self, value: float) -> int:
        return round(value * self.u)

    def text(self, style: str, text: str, x: float, y: float, width: float, size: int, color: str,
             accent: str | None = None) -> dict:
        extent = st.measure(text, style, int(width), size, self.font)
        if extent.width > int(width) + 1:
            self.too_wide.add(style)
        layer = {"id": str(uuid.uuid4()), "type": "text", "style": style, "x": x, "y": y, "width": int(width),
                 "height": int(extent.height) + 2, "text": text, "size": size, "color": color}
        if accent:
            layer["accent"] = accent
        return layer

    @staticmethod
    def shape(name: str, x: float, y: float, width: float, height: float, color: str, corners=(),
              radius: float = 0.0) -> dict:
        return {"id": str(uuid.uuid4()), "type": "shape", "name": name, "x": x, "y": y, "width": width,
                "height": height, "color": color, "corners": list(corners), "radius": radius}

    def logo(self, logo: tuple[str, tuple[int, int] | None] | None,
             assets: list[tuple[str, tuple[int, int] | None]], width: float) -> _Block | None:
        """The logo, any other brand asset beside it after a thin line, and on Indigo a white plate behind them."""
        if logo is None:
            return None
        link, logo_px = logo
        max_h = self.px(44)
        plate_x = round(max_h * 0.5) if self.theme.plate else 0
        plate_y = round(max_h * 0.36) if self.theme.plate else 0
        room = width - 2 * plate_x
        lw, lh = _fit_box(logo_px, min(room, 0.34 * self.w), max_h, (0.30 * self.w, self.px(40)))
        layers = [{"id": str(uuid.uuid4()), "type": "logo", "x": plate_x, "y": plate_y, "width": lw, "height": lh,
                   "asset_link": link}]
        x = plate_x + lw
        for asset_link, asset_px in assets:
            aw, ah = _fit_box(asset_px, 0.20 * self.w, lh * 0.9, (0.14 * self.w, lh * 0.8))
            gap = self.px(20)
            if x + 2 * gap + aw > plate_x + room:
                self.skipped.append(f"the asset {asset_link} (no room beside the logo)")
                continue
            layers.append(self.shape("Divider", x + gap, plate_y, max(1, self.px(2)), lh, DIVIDER))
            layers.append({"id": str(uuid.uuid4()), "type": "asset", "x": x + 2 * gap, "y": plate_y + (lh - ah) / 2,
                           "width": aw, "height": ah, "asset_link": asset_link})
            x += 2 * gap + aw
        height = lh + 2 * plate_y
        if self.theme.plate:
            layers.insert(0, self.shape("Logo plate", 0, 0, x + plate_x, height, WHITE, ("tl", "br"), 0.014))
        return _Block(height, layers)

    def _chip(self, name: str, style: str, text: str, width: float, size: int, pad_x: int, pad_y: int,
              fill: str, color: str, radius: float) -> _Block:
        """A label or a button: the text on a shape with two rounded corners, its capitals centred."""
        inner = max(1, int(width) - 2 * pad_x)
        extent = st.measure(text, style, inner, size, self.font)
        chip_w = min(width, math.ceil(extent.width) + 2 * pad_x + 2)
        label = self.text(style, text, pad_x, pad_y, chip_w - 2 * pad_x, size, color)
        visible = extent.height - st.descent(style, size, self.font)
        chip_h = round(visible + 2 * pad_y)
        return _Block(chip_h, [self.shape(name, 0, 0, chip_w, chip_h, fill, ("tl", "br"), radius), label])

    def label(self, text: str, width: float) -> _Block | None:
        if not text:
            return None
        size = max(self.px(13), round(self.body * 0.62))
        return self._chip("Label", "label", text, width, size, round(size * 0.8), round(size * 0.55),
                          self.theme.label, self.theme.label_text, 0.008)

    def title(self, text: str, width: float) -> tuple[_Block | None, int]:
        if not text:
            return None, 0
        layer = self.text("title", split_title(text), 0, 0, width, self.title_size, self.theme.title,
                          self.theme.title_accent)
        lines = st.measure(layer["text"], "title", int(width), self.title_size, self.font).lines
        return _Block(layer["height"] - 2, [layer]), lines

    def bar(self) -> _Block:
        return _Block(self.px(6), [self.shape("Accent bar", 0, 0, self.px(54), self.px(6), self.theme.bar)])

    def paragraph(self, style: str, text: str, width: float, size: int, accent: str | None = None
                  ) -> _Block | None:
        if not text:
            return None
        layer = self.text(style, text, 0, 0, width, size, self.theme.text, accent)
        return _Block(layer["height"] - 2, [layer])

    def button(self, text: str, width: float) -> _Block | None:
        if not text:
            return None
        size = max(self.px(14), round(self.body * 0.86))
        return self._chip("Button", "button", text, width, size, round(size * 1.05), round(size * 0.78),
                          self.theme.button, self.theme.button_text, 0.016)

    def contact(self, text: str, width: float) -> _Block | None:
        if not text:
            return None
        size = max(self.px(13), round(self.body * 0.66))
        if st.measure(text, "note", 100_000, size, self.font).width > width:
            text = text.replace(" | ", "\n")
        return self.paragraph("note", text, width, size)


def _attempt(text: PostText, design: Design, size: tuple[int, int], font: Path, body: int, title: int,
             logo, assets, strict: bool = True) -> tuple[bool, list[dict], list[str], set[str]]:
    """One layout at these sizes: (fits, layers in px, what was skipped, the parts that do not fit). With `strict`
    False the layout is made even when it does not fit (the last resort)."""
    theme = _THEMES[design.surface]
    b = _Builder(size, font, theme, body, title)
    _, _, (px_, py_, pw, ph) = _layout_areas(design, size)
    pad = _PAD * min(size)
    x0, y0, iw, ih = px_ + pad, py_ + pad, pw - 2 * pad, ph - 2 * pad
    g = b.px
    content: list[dict] = []
    overflow: set[str] = set()

    if _two_columns(design, (iw, ih)):
        gutter = g(52)
        has_right = bool(text.subheadline or text.points or text.cta or text.contact)
        left_w = round((iw - gutter) * 0.54) if has_right else iw
        right_w = iw - gutter - left_w
        title_block, title_lines = b.title(text.headline, left_w)
        label = b.label(text.label, left_w)
        left = _column([(b.logo(logo, assets, left_w), 0), (label, g(34)),
                        (title_block, g(22) if label else g(34)), (b.bar(), g(22))])
        right = _column([(b.paragraph("sub", text.subheadline, right_w, round(b.body * 1.06)), 0),
                         (b.paragraph("points", "\n".join(text.points), right_w, b.body, theme.marker), g(30)),
                         (b.button(text.cta, right_w), g(34)), (b.contact(text.contact, right_w), g(16))])
        if (left is not None and left.height > ih) or (title_lines > _MAX_TITLE_LINES and title > _TITLE_SIZES[-1]):
            overflow.add("left")
        if right is not None and right.height > ih:
            overflow.add("right")
        if left is not None:
            content += _offset(left.layers, x0, y0 + max(0.0, (ih - left.height) / 2))
        if right is not None:
            content += _offset(right.layers, x0 + left_w + gutter, y0 + max(0.0, (ih - right.height) / 2))
    else:
        title_block, title_lines = b.title(text.headline, iw)
        head = b.logo(logo, assets, iw)
        middle = _column([(b.label(text.label, iw), 0), (title_block, g(22)), (b.bar(), g(22)),
                          (b.paragraph("sub", text.subheadline, iw, round(b.body * 1.06)), g(24)),
                          (b.paragraph("points", "\n".join(text.points), iw, b.body, theme.marker), g(32))])
        foot = _column([(b.button(text.cta, iw), 0), (b.contact(text.contact, iw), g(18))])
        min_gap = g(40)
        top = head.height + min_gap if head else 0.0
        bottom = foot.height + min_gap if foot else 0.0
        middle_h = middle.height if middle else 0.0
        if top + middle_h + bottom > ih or (title_lines > _MAX_TITLE_LINES and title > _TITLE_SIZES[-1]):
            overflow.add("stack")
        if head:
            content += _offset(head.layers, x0, y0)
        if foot:
            content += _offset(foot.layers, x0, y0 + ih - foot.height)
        if middle:
            a = y0 + (head.height if head else 0.0)
            z = y0 + ih - (foot.height if foot else 0.0)
            content += _offset(middle.layers, x0, a + max(0.0, (z - a - middle_h) / 2))

    # A word wider than its box: a smaller size, or that text left out. (Leaving content out does not shorten the
    # headline or the button, so at the smallest sizes they are accepted as they are: render_styled_text draws them
    # a little smaller, inside their boxes.)
    wide = b.too_wide - ({"title", "button"} if (body, title) == (_BODY_SIZES[-1], _TITLE_SIZES[-1]) else set())
    for style in wide:
        overflow.add({"note": "contact", "sub": "subheadline", "points": "points", "label": "label"}.get(style, "size"))
    if strict and overflow:
        return False, [], [], overflow
    if overflow:  # the last resort: nothing may reach the picture, whatever does not fit
        content = _inside(content, y0 + ih, b.skipped)

    # The text area's own layer (the page under it is the same colour; for glass, the frosted panel): it keeps the
    # image's design, so the post's next image gets a different one.
    panel = {"id": str(uuid.uuid4()), "name": "Text panel", "x": px_, "y": py_, "width": pw, "height": ph,
             "corners": [], "radius": 0.0, "design": design.key}
    if theme.panel is None:
        panel.update(type="panel", shadow=False)  # frosted glass, with no shadow falling on the picture
    else:
        panel.update(type="shape", color=theme.panel)
    back = [panel]
    if design.shape == "split":
        stripe = max(2.0, _STRIPE * min(size))
        stripe_box = {"left": (px_ + pw - stripe, 0, stripe, ph), "right": (px_, 0, stripe, ph),
                      "top": (0, py_ + ph - stripe, pw, stripe), "bottom": (0, py_, pw, stripe)}[design.zone]
        back.append(b.shape("Edge stripe", *stripe_box, theme.stripe))
    shapes = [layer for layer in content if layer["type"] == "shape"]
    texts = [layer for layer in content if layer["type"] == "text"]
    images = [layer for layer in content if layer["type"] in ("logo", "asset")]
    return not overflow, back + shapes + texts + images, b.skipped, overflow


def _inside(layers: list[dict], bottom: float, skipped: list[str]) -> list[dict]:
    """The layers cut at the text area's bottom edge: a text that runs past it gets a shorter box (render_styled_text
    draws it smaller, inside the box); anything else that runs past it, or a text that starts below it, is left out."""
    out = []
    for layer in layers:
        if layer["y"] + layer["height"] <= bottom:
            out.append(layer)
        elif layer["type"] == "text" and layer["y"] < bottom - 8:
            out.append({**layer, "height": bottom - layer["y"]})
        else:
            skipped.append(f"the {layer.get('style') or layer.get('name') or layer['type']} (no room)")
    return out


def _to_fractions(layers: list[dict], size: tuple[int, int]) -> list[dict]:
    """Pixel boxes as fractions of the image. +0.5 px on text, logo and asset boxes (not shapes, panels or icons) so
    render_layers' int() gives back these exact pixels (text then wraps as it was measured); a text's size is a
    fraction of the image height."""
    w, h = size
    out = []
    for layer in layers:
        pad = 0.0 if layer["type"] in ("shape", "panel", "icon") else 0.5
        frac = {**layer, "x": (layer["x"] + pad) / w, "y": (layer["y"] + pad) / h,
                "width": (layer["width"] + pad) / w, "height": (layer["height"] + pad) / h}
        if layer["type"] == "text":
            frac["size"] = layer["size"] / h
        out.append(frac)
    return out


def plan_design(
    text: PostText,
    design: Design,
    *,
    brand_file_link: str | None = None,
    logo_path: Path | None = None,
    assets: list[tuple[str, Path | None]] | None = None,
    size: tuple[int, int] = (1024, 1024),
    font_path: Path | None = None,
) -> DesignPlan:
    """The layers of a post image in this design, where its picture goes and what size to ask for (see the module
    notes). `assets`: other brand assets to show beside the logo, (link, file path)."""
    font = font_path or cp.DEFAULT_FONT_PATH
    logo = (brand_file_link, _image_px(logo_path)) if brand_file_link else None
    asset_sizes = [(link, _image_px(path)) for link, path in assets or []]
    (fx, fy, fw, fh), corners, (_, _, tw, th) = _layout_areas(design, size)
    frame = {"x": fx / size[0], "y": fy / size[1], "width": fw / size[0], "height": fh / size[1],
             "corners": corners, "radius": _RADIUS[design.shape]}
    picture_size = _picture_size(fw, fh)
    pad = 2 * _PAD * min(size)
    two_columns = _two_columns(design, (tw - pad, th - pad))
    current, left_out = text, []

    def done(layers: list[dict], body: int, left: list[str]) -> DesignPlan:
        return DesignPlan(design, _to_fractions(layers, size), frame, picture_size, size,
                          round(body * min(size) / 1024), left)

    with st.FONT_LOCK:
        while True:
            # At the smallest sizes first: when even they do not fit, something must be left out.
            fits, _, _, overflow = _attempt(current, design, size, font, _BODY_SIZES[-1], _TITLE_SIZES[-1], logo,
                                            asset_sizes)
            if fits:
                for body in _BODY_SIZES:
                    for title in _TITLE_SIZES:
                        if title < _TITLE_TO_BODY * body:
                            break
                        fits, layers, skipped, _ = _attempt(current, design, size, font, body, title, logo,
                                                            asset_sizes)
                        if fits:
                            return done(layers, body, left_out + skipped)
            dropped = _drop(current, overflow, two_columns)
            if dropped is None:
                break
            current, what = dropped
            left_out.append(what)
        # Not even the headline and the button fit (a very long headline): smaller than usual, as large as fits.
        for title in range(_TITLE_SIZES[-1] - 2, _LAST_TITLE - 1, -2):
            body = max(_LAST_BODY, min(_BODY_SIZES[-1], round(title / _TITLE_TO_BODY)))
            fits, layers, skipped, _ = _attempt(current, design, size, font, body, title, logo, asset_sizes)
            if fits:
                return done(layers, body, left_out + skipped + ["(text smaller than usual)"])
        # Still too long: the smallest of those, cut at the text area's edge (_inside).
        _, layers, skipped, _ = _attempt(current, design, size, font, _LAST_BODY, _LAST_TITLE, logo, asset_sizes,
                                         strict=False)
    return done(layers, _LAST_BODY, left_out + skipped + ["(still too long)"])


def _framed(picture: Image.Image, box: tuple[int, int]) -> Image.Image:
    """The picture at the frame's full size: trimmed to fill it when its shape is close to the frame's; otherwise
    shown whole, centred on a soft blur of itself, so nothing of it is cut off."""
    ratio, frame_ratio = picture.width / picture.height, box[0] / box[1]
    if 1 - min(ratio / frame_ratio, frame_ratio / ratio) <= _MAX_TRIM:
        return ImageOps.fit(picture, box, Image.LANCZOS, centering=(0.5, 0.5))
    out = ImageOps.fit(picture, box, Image.LANCZOS).filter(ImageFilter.GaussianBlur(_PAGE_BLUR * min(box)))
    whole = ImageOps.contain(picture, box, Image.LANCZOS)
    out.paste(whole, ((box[0] - whole.width) // 2, (box[1] - whole.height) // 2))
    return out


def compose_background(picture_png: bytes, plan: DesignPlan) -> bytes:
    """The version's background: the page (the surface colour; for glass, a soft blur of the picture) with the
    picture in its frame."""
    size = plan.size
    picture = Image.open(io.BytesIO(picture_png)).convert("RGB")
    theme = _THEMES[plan.design.surface]
    if theme.panel is None:
        page = ImageOps.fit(picture, size, Image.LANCZOS).filter(ImageFilter.GaussianBlur(_PAGE_BLUR * min(size)))
    else:
        page = Image.new("RGB", size, st._rgb(theme.panel, WHITE))
    got = st.shape_mask(size, plan.frame)
    if got is not None:
        mask, xy = got
        frame = plan.frame
        # The frame's full size (it may run off the page), so the crop is the same whichever part shows.
        full = (max(1, round(frame["width"] * size[0])), max(1, round(frame["height"] * size[1])))
        offset = (xy[0] - round(frame["x"] * size[0]), xy[1] - round(frame["y"] * size[1]))
        fitted = _framed(picture, full)
        page.paste(fitted.crop((offset[0], offset[1], offset[0] + mask.width, offset[1] + mask.height)), xy, mask)
    out = io.BytesIO()
    page.save(out, format="PNG")
    return out.getvalue()
