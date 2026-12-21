"""Styled text and plain shapes for the post designs (visual_agent/post_design.py), drawn by render_layers
(compositor.py).

A text layer with a `style` (one of STYLES) is drawn by render_styled_text: kerned (HarfBuzz, see compositor.py),
the first letter's visible edge on the box's left edge and the capitals' tops on its top edge, at the layer's `size`
or smaller when the box is too small for it. Its `color` replaces the style's text colour, and its `accent` the
style's second colour (the headline's first part, a bullet's lead words and its marker). A layer's `highlight`
(phrases, such as a product name) draws those words in the accent colour wherever they appear.

A "shape" layer (a panel, a band, a button, a bar) is one colour, or with `color_to` a diagonal fade from `color`
(top left) to `color_to` (bottom right), with only the corners named in `corners` rounded, and with `outline` a thin
line of that colour along its inside edge; with `point: "right"` its right side comes to a point (an arrow, such as
the one-pager's "Next Step" block). A side that touches the image's edge runs past it, so no rounded corner shows
there (render_shape).
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageOps

from . import compositor as cp

# DynaTech brand colours (brand guidelines): Indigo, Curious Blue, Green Peas, Cosmic Latte; INK, TINT and DIVIDER
# are neutrals.
INDIGO = "#263367"
BLUE = "#1D99D5"
GREEN = "#83C041"
CREAM = "#FFF9E9"  # Cosmic Latte
INK = "#2B2F3A"  # body text: a dark grey, softer than black
WHITE = "#FFFFFF"
TINT = "#EAF5FB"  # Curious Blue at about 9% on white
DIVIDER = "#C9CEDB"  # the thin line between the logo and a partner badge

SHAPE_RADIUS = 0.03  # a shape's rounded-corner radius when it has none, fraction of the image's shorter side
POINT_DEPTH = 0.35  # a pointed side's depth, share of the shape's height (at most half its width)
OUTLINE_WIDTH = 0.0016  # a shape's outline, fraction of the image's shorter side (2 px on a 1080 px page)


@dataclass(frozen=True)
class _Style:
    color: str  # the text colour (a layer's own `color` replaces it)
    weight: int = 400
    first_weight: int | None = None  # the first paragraph's weight (title, intro, cta)
    rest_scale: float = 1.0  # size of the paragraphs after the first, as a share of the size (title, cta)
    first_color: str | None = None  # title: the colour of its first part, when it has two (a layer's `accent`)
    lead: bool = False  # the "Lead:" words in lead_weight without a marker (benefit; bullets always have them)
    lead_weight: int = 700  # bullets: the "Lead:" words
    lead_color: str | None = None  # (a layer's `accent`)
    marker: str | None = None  # bullets: the colour of the small square before each one (a layer's `accent`)
    leading: float = 1.4  # baseline to baseline, as a multiple of the line's size
    paragraph_gap: float = 0.0  # extra space before each paragraph after the first, as a multiple of the size
    align: str = "left"
    tracking: float = 0.0  # extra space after each letter, as a share of the size (a label in capitals)
    balance: bool = False  # spread the words evenly over the lines a paragraph needs (no stranded last word)


_STYLES: dict[str, _Style] = {
    # The post designs (post_design.py).
    "title": _Style(color=INDIGO, weight=600, first_weight=700, rest_scale=0.8, first_color=BLUE, leading=1.12,
                    paragraph_gap=0.08, balance=True),
    "sub": _Style(color=INK, weight=400, leading=1.36, paragraph_gap=0.4),
    "points": _Style(color=INK, weight=600, marker=BLUE, leading=1.28, paragraph_gap=0.5),
    "button": _Style(color=WHITE, weight=600, leading=1.25, paragraph_gap=0.15, align="center", balance=True),
    "note": _Style(color=INK, weight=500, leading=1.4),
    "label": _Style(color=INDIGO, weight=700, leading=1.2, tracking=0.08, balance=True),
    # The one-pager page (one_pager.py).
    "lead_in": _Style(color=WHITE, weight=400, leading=1.45, paragraph_gap=0.4),
    "pill": _Style(color=WHITE, weight=700, leading=1.2, align="center", balance=True),
    # An item: its short title (bold, the layer's `accent`), then its line, a little smaller.
    "item": _Style(color=INK, weight=400, first_weight=700, first_color=INDIGO, rest_scale=0.9, leading=1.32,
                   paragraph_gap=0.3),
    "section": _Style(color=WHITE, weight=700, leading=1.2, balance=True),
    # A Section 2 item: its "Label:" bold, then its line, on one paragraph.
    "benefit": _Style(color=WHITE, weight=400, lead=True, leading=1.34, paragraph_gap=0.3),
    "step": _Style(color=WHITE, weight=700, leading=1.15, align="center", balance=True),  # "Next Step"
    "footer": _Style(color=INK, weight=600, leading=1.32),  # the call to action
    "website": _Style(color=BLUE, weight=600, leading=1.3),
    # The full-page one-pager of 18 Dec 2026: kept so the layers of a version made then still draw.
    "intro": _Style(color=WHITE, weight=400, first_weight=600, leading=1.42, paragraph_gap=0.45),
    "heading": _Style(color=INDIGO, weight=700, leading=1.2),
    "bullets": _Style(color=INK, weight=400, lead_color=INDIGO, marker=BLUE, leading=1.36, paragraph_gap=0.5),
    "body": _Style(color=INK, weight=400, leading=1.42, paragraph_gap=0.45),
    "cta": _Style(color=WHITE, weight=400, first_weight=700, rest_scale=0.82, leading=1.32, paragraph_gap=0.35,
                  align="center"),
}
STYLES = tuple(_STYLES)
_LEAD_RE = re.compile(r"^(.{2,60}?:)\s+(\S.*)$")
_MIN_SIZE = 10
# The fonts below are cached and shared; requests run in several threads, so measuring and drawing take turns.
FONT_LOCK = threading.RLock()


@dataclass(frozen=True)
class _Word:
    text: str
    face: cp._Face
    color: str
    tracking: float  # px


@dataclass(frozen=True)
class _Line:
    words: tuple[tuple[float, _Word], ...]  # (pen x from the line's start, word)
    width: float
    baseline: float  # from the top of the text box
    indent: float
    marker: bool  # the first line of a bullet: a marker is drawn before it


class TextExtent(NamedTuple):
    height: float  # from the capitals' tops on the first line to the descenders on the last
    lines: int
    width: float  # the widest line, with its indent


@lru_cache(maxsize=256)
def _face(font_path: str, size: int, weight: int) -> cp._Face:
    return cp._load_face(Path(font_path), size, weight)


@lru_cache(maxsize=8192)
def _width(text: str, face: cp._Face) -> float:
    return cp._text_width(text, face)


def _word_width(word: _Word) -> float:
    return _width(word.text, word.face) + word.tracking * len(word.text)


def _rgb(value, fallback: str) -> tuple[int, int, int]:
    """A colour such as "#263367" as (r, g, b); the fallback for anything that is not a colour."""
    for candidate in (value, fallback):
        try:
            return ImageColor.getrgb(str(candidate))[:3]
        except (ValueError, TypeError):
            continue
    return 0, 0, 0


def _colour(value) -> str | None:
    """A layer's colour as "#rrggbb", or None when it has none (or it is not a colour)."""
    if not value:
        return None
    try:
        return "#%02x%02x%02x" % ImageColor.getrgb(str(value))[:3]
    except (ValueError, TypeError):
        return None


def _bare(word: str) -> str:
    return re.sub(r"^\W+|\W+$", "", word).lower()


def _highlighted(words: list[_Word], phrases: tuple[str, ...], color: str,
                 available: float | None = None) -> list[_Word]:
    """The words with every run that spells one of `phrases` (case and punctuation at the ends ignored) in `color`.
    With `available` (the line's width), each such run that fits on one line is kept on one line (one word to the
    wrap), so a product name is never split between two lines."""
    bare = [_bare(w.text) for w in words]
    out = list(words)
    spans: set[tuple[int, int]] = set()
    for phrase in phrases:
        target = [_bare(w) for w in phrase.split() if _bare(w)]
        for start in range(len(words) - len(target) + 1) if target else ():
            if bare[start:start + len(target)] == target:
                for i in range(start, start + len(target)):
                    out[i] = _Word(out[i].text, out[i].face, color, out[i].tracking)
                spans.add((start, start + len(target)))
    if available is None:
        return out
    limit = len(out)
    for start, end in sorted(spans, reverse=True):  # from the end, so the earlier positions still hold
        run = out[start:end]
        if end > limit or end - start < 2 or len({w.face for w in run}) > 1:
            continue
        joined = _Word(" ".join(w.text for w in run), run[0].face, color, run[0].tracking)
        if _word_width(joined) - joined.tracking <= available:
            out[start:end] = [joined]
            limit = start
    return out


def _paragraphs(text: str, style: _Style, size: int, font: str, color: str, accent: str | None,
                highlight: tuple[str, ...] = (), available: float | None = None) -> list[list[_Word]]:
    paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    tracking = style.tracking * size
    out: list[list[_Word]] = []
    for i, para in enumerate(paragraphs):
        runs: list[tuple[str, cp._Face, str]]
        if style.marker is not None or style.lead:
            lead = _LEAD_RE.match(para)
            body_face = _face(font, size, style.weight)
            if lead:
                runs = [(lead[1], _face(font, size, style.lead_weight), accent or style.lead_color or color),
                        (lead[2], body_face, color)]
            else:
                runs = [(para, body_face, color)]
        elif i == 0:
            first_color = (accent or style.first_color or color) if style.first_color and len(paragraphs) > 1 \
                else color
            runs = [(para, _face(font, size, style.first_weight or style.weight), first_color)]
        else:
            runs = [(para, _face(font, max(_MIN_SIZE, round(size * style.rest_scale)), style.weight), color)]
        words = [_Word(word, face, c, tracking) for chunk, face, c in runs for word in chunk.split()]
        out.append(_highlighted(words, highlight, accent or style.first_color or BLUE, available) if highlight
                   else words)
    return out


def _wrap(words: list[_Word], available: float) -> list[tuple[tuple[float, _Word], ...]]:
    """Greedy word wrap; each line is its words with their pen x from the line's start."""
    lines: list[tuple[tuple[float, _Word], ...]] = []
    current: list[tuple[float, _Word]] = []
    end = 0.0
    for word in words:
        if current:
            previous = current[-1][1]
            x = end + _width(" ", previous.face) + previous.tracking
            if x + _word_width(word) - word.tracking > available:
                lines.append(tuple(current))
                current, x = [], 0.0
        else:
            x = 0.0
        current.append((x, word))
        end = x + _word_width(word) - word.tracking  # no letter space after a line's last letter
    if current:
        lines.append(tuple(current))
    return lines


def _balanced(words: list[_Word], available: float) -> list[tuple[tuple[float, _Word], ...]]:
    """The same number of lines as a plain wrap, with the words spread evenly over them (like CSS `text-wrap:
    balance`): the narrowest width that still needs no more lines."""
    lines = _wrap(words, available)
    if len(lines) < 2:
        return lines
    low, high = max(_word_width(w) - w.tracking for w in words), float(available)
    if low >= high:
        return lines
    for _ in range(12):
        mid = (low + high) / 2
        if len(_wrap(words, mid)) <= len(lines):
            high = mid
        else:
            low = mid
    return _wrap(words, high)


def _layout(text: str, style_name: str, width: int, size: int, font: str, color: str | None = None,
            accent: str | None = None, highlight: tuple[str, ...] = ()) -> tuple[list[_Line], float]:
    """The lines of a styled text block at `size` px in a box `width` px wide, and the block's height (from the
    capitals' tops on the first line to the descenders on the last)."""
    style = _STYLES[style_name]
    indent = round(size * 1.15) if style.marker else 0
    lines: list[_Line] = []
    baseline: float | None = None
    last_faces: list[cp._Face] = []
    for para in _paragraphs(text, style, size, font, color or style.color, accent, highlight, width - indent):
        wrapped = _balanced(para, width - indent) if style.balance else _wrap(para, width - indent)
        for index, words in enumerate(wrapped):
            faces = [w.face for _, w in words]
            line_size = max(f.size for f in faces)
            if baseline is None:
                baseline = float(max(cp._cap_height(f) for f in faces))
            else:
                baseline += line_size * style.leading + (style.paragraph_gap * size if index == 0 else 0.0)
            last_x, last_word = words[-1]
            lines.append(_Line(words, last_x + _word_width(last_word) - last_word.tracking, baseline, indent,
                               bool(style.marker) and index == 0))
            last_faces = faces
    if baseline is None:
        return [], 0.0
    return lines, baseline + max(cp._descent(f) for f in last_faces)


def measure(text: str, style_name: str, width: int, size: int, font_path: Path | None = None,
            highlight: tuple[str, ...] = ()) -> TextExtent:
    """How large a styled text block is in a box `width` px wide at `size` px - what render_styled_text draws (with
    the layer's `highlight`: a highlighted phrase is kept on one line)."""
    with FONT_LOCK:
        return _measure(text, style_name, int(width), int(size), str(font_path or cp.DEFAULT_FONT_PATH),
                        tuple(highlight))


@lru_cache(maxsize=4096)
def _measure(text: str, style_name: str, width: int, size: int, font: str,
             highlight: tuple[str, ...] = ()) -> TextExtent:
    lines, height = _layout(text, style_name, width, size, font, highlight=highlight)
    return TextExtent(height, len(lines), max((line.indent + line.width for line in lines), default=0.0))


def descent(style_name: str, size: int, font_path: Path | None = None) -> int:
    """How far a style's letters reach below the baseline at `size` px: a label or a button centres its capitals,
    not the space kept under them for descenders."""
    style = _STYLES[style_name]
    with FONT_LOCK:
        return cp._descent(_face(str(font_path or cp.DEFAULT_FONT_PATH), size, style.weight))


def cap_height(style_name: str, size: int, font_path: Path | None = None) -> int:
    """How tall a style's capitals are at `size` px: an icon beside a text's first line is centred on them."""
    style = _STYLES[style_name]
    with FONT_LOCK:
        return cp._cap_height(_face(str(font_path or cp.DEFAULT_FONT_PATH), size, style.weight))


def render_styled_text(image: Image.Image, layer: dict, font_path: Path | None = None) -> None:
    """Draws a styled text layer (`style` one of STYLES) in place: at its `size` (fraction of the image height),
    or smaller when that does not fit the layer's box (the box was made smaller, or the text longer, in the canvas
    window); with no `size`, as large as fits. The first letter's visible edge sits on the box's left edge (centred
    lines: in the middle of the box) and the capitals' tops on its top edge."""
    with FONT_LOCK:
        _render_styled_text(image, layer, font_path)


def _render_styled_text(image: Image.Image, layer: dict, font_path: Path | None) -> None:
    text = (layer.get("text") or "").strip()
    style_name = layer.get("style")
    if not text or style_name not in _STYLES:
        return
    style = _STYLES[style_name]
    font = str(font_path or cp.DEFAULT_FONT_PATH)
    box_x = int(layer["x"] * image.width)
    box_y = int(layer["y"] * image.height)
    box_w = max(1, int(layer["width"] * image.width))
    box_h = max(1, int(layer["height"] * image.height))
    color = _colour(layer.get("color")) or style.color
    accent = _colour(layer.get("accent"))
    highlight = layer.get("highlight")
    highlight = tuple(str(h) for h in highlight if str(h).strip()) if isinstance(highlight, (list, tuple)) else ()

    size = round(float(layer.get("size") or 0) * image.height) or min(96, box_h)
    size = max(_MIN_SIZE, min(size, 200))
    while True:
        lines, height = _layout(text, style_name, box_w, size, font, color, accent, highlight)
        too_wide = any(line.indent + line.width > box_w + 1 for line in lines)
        if (height <= box_h + 1 and not too_wide) or size <= _MIN_SIZE:
            break
        size -= 1

    draw = ImageDraw.Draw(image)
    marker_rgb = _rgb(accent or style.marker, BLUE) if style.marker else None
    for line in lines:
        first = line.words[0][1]
        if style.align == "center":
            start = box_x + (box_w - line.width) / 2
        else:
            start = box_x + line.indent - cp._ink_left(first.face, first.text[0])
        baseline = box_y + line.baseline
        for x, word in line.words:
            _draw_word(draw, start + x, baseline, word, _rgb(word.color, style.color))
        if line.marker and marker_rgb is not None:
            side = max(4, round(size * 0.42))
            x_height = -first.face.font.getbbox("x", anchor="ls")[1]
            top = baseline - x_height / 2 - side / 2
            draw.rounded_rectangle([box_x, top, box_x + side, top + side], radius=max(1, side // 4),
                                   fill=marker_rgb)


def _draw_word(draw: ImageDraw.ImageDraw, pen_x: float, baseline: float, word: _Word, fill) -> None:
    if not word.tracking:
        cp._draw_at_pen(draw, pen_x, baseline, word.text, word.face, fill)
        return
    shaped = cp._pen_offsets(word.text, word.face)
    offsets = shaped[0] if shaped is not None else [word.face.font.getlength(word.text[:i])
                                                    for i in range(len(word.text))]
    for i, (char, offset) in enumerate(zip(word.text, offsets)):
        draw.text((pen_x + offset + i * word.tracking, baseline), char, font=word.face.font, fill=fill, anchor="ls")


# --- Shapes ----------------------------------------------------------------------------------------------------------

def gradient(size: tuple[int, int], start, end) -> Image.Image:
    """An RGB image fading diagonally from `start` (top-left) to `end` (bottom-right); one colour when they match."""
    width, height = max(1, size[0]), max(1, size[1])
    a, b = _rgb(start, WHITE), _rgb(end, WHITE)
    if a == b:
        return Image.new("RGB", (width, height), a)
    ramp = Image.linear_gradient("L")  # 256 x 256, black at the top to white at the bottom
    down = ramp.resize((width, height), Image.BILINEAR)
    across = ramp.rotate(90, expand=True).resize((width, height), Image.BILINEAR)  # black on the left
    mask = Image.blend(down, across, 0.5)
    return Image.composite(Image.new("RGB", (width, height), b), Image.new("RGB", (width, height), a), mask)


def shape_mask(image_size: tuple[int, int], layer: dict) -> tuple[Image.Image, tuple[int, int]] | None:
    """The shape's mask, only as large as the part of the image it covers, and where that part starts. A side that
    touches the image's edge runs past it, so no rounded corner shows there."""
    width, height = image_size
    radius = layer.get("radius")
    radius = max(0.0, float(SHAPE_RADIUS if radius is None else radius)) * min(width, height)
    corners = set(layer.get("corners") or [])
    x0, y0 = layer["x"] * width, layer["y"] * height
    x1, y1 = x0 + layer["width"] * width, y0 + layer["height"] * height
    bleed = 2 * radius + 2
    if layer["x"] <= 0.002:
        x0 = -bleed
    if layer["y"] <= 0.002:
        y0 = -bleed
    if layer["x"] + layer["width"] >= 0.998:
        x1 = width + bleed
    if layer["y"] + layer["height"] >= 0.998:
        y1 = height + bleed
    left, top = max(0, int(x0)), max(0, int(y0))
    right, bottom = min(width, int(round(x1))), min(height, int(round(y1)))
    if right <= left or bottom <= top:
        return None
    w, h = right - left, bottom - top
    if layer.get("point") == "right":
        return _pointed_mask(x0 - left, y0 - top, x1 - left, y1 - top, (w, h), radius, corners), (left, top)
    if radius < 1 or not corners:
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rectangle([x0 - left, y0 - top, x1 - left - 1, y1 - top - 1], fill=255)
        return mask, (left, top)
    ss = cp._SUPERSAMPLE
    mask = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [(x0 - left) * ss, (y0 - top) * ss, (x1 - left) * ss, (y1 - top) * ss],
        radius=radius * ss,
        fill=255,
        corners=tuple(key in corners for key in cp._CORNER_KEYS),
    )
    return mask.resize((w, h), Image.LANCZOS), (left, top)


def _pointed_mask(x0: float, y0: float, x1: float, y1: float, size: tuple[int, int], radius: float,
                  corners: set[str]) -> Image.Image:
    """A shape whose right side comes to a point halfway down (only its left corners can be rounded)."""
    ss = cp._SUPERSAMPLE
    depth = min((y1 - y0) * POINT_DEPTH, (x1 - x0) / 2)
    mask = Image.new("L", (size[0] * ss, size[1] * ss), 0)
    draw = ImageDraw.Draw(mask)
    body = [x0 * ss, y0 * ss, (x1 - depth) * ss, y1 * ss]
    left = tuple(key in corners and key in ("tl", "bl") for key in cp._CORNER_KEYS)
    if radius >= 1 and any(left):
        draw.rounded_rectangle(body, radius=radius * ss, fill=255, corners=left)
    else:
        draw.rectangle(body, fill=255)
    draw.polygon([((x1 - depth) * ss - 1, y0 * ss), (x1 * ss, (y0 + y1) / 2 * ss), ((x1 - depth) * ss - 1, y1 * ss)],
                 fill=255)
    return mask.resize(size, Image.LANCZOS)


def render_shape(image: Image.Image, layer: dict) -> None:
    """Draws a "shape" layer (a panel, band, button or bar in one colour, or in a fade to `color_to`) in place."""
    if layer.get("width", 0) <= 0 or layer.get("height", 0) <= 0:
        return
    got = shape_mask(image.size, layer)
    if got is None:
        return
    mask, xy = got
    color_to = _colour(layer.get("color_to"))
    if color_to:
        fill = gradient(mask.size, _colour(layer.get("color")) or INDIGO, color_to).convert("RGBA")
    else:
        fill = Image.new("RGBA", mask.size, (*_rgb(layer.get("color"), INDIGO), 255))
    image.paste(fill, xy, mask)
    outline = _colour(layer.get("outline"))
    if outline:
        width = max(1, round(OUTLINE_WIDTH * min(image.size)))
        # Padded first: the mask is cropped to the shape, and the filter sees no outside at a cropped edge.
        padded = ImageOps.expand(mask, border=width + 1, fill=0)
        inner = padded.filter(ImageFilter.MinFilter(2 * width + 1)).crop(
            (width + 1, width + 1, width + 1 + mask.width, width + 1 + mask.height))
        ring = ImageChops.subtract(mask, inner)
        image.paste(Image.new("RGBA", mask.size, (*_rgb(outline, DIVIDER), 255)), xy, ring)
