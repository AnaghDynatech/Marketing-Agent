"""The one-pager page (21 Dec 2026): Marketing's one-pager structure on a 1080 x 1350 page.

Marketing's guidelines (Guidelines/DynaTech LinkedIn Content Guidelines.docx, section 3) and their own one-pagers of
18, 24 and 25 Feb 2026 (Posts Folder/2026/Posts/2_February) set the page, top to bottom:

- the top: the logo lockup (the brand's "logo" asset: DynaTech Systems | Microsoft Solutions Partner) at the top
  left; under it the eye-catcher label (when the Content agent asked for one), the Title and the Subtitle on a white
  pill; the hero picture at the top right, in a frame with rounded corners, as tall as the text beside it (in a shape
  the image model's square or 3:2 picture fills with little trimmed, _hero_height). The product the Title names
  (Marketing's product list, product_highlights) is in Curious Blue and the rest in Indigo, as Marketing's one-pagers
  set it (user, 21 Dec 2026); a Title that names none is split in two colours (post_design.split_title);
- the Introduction: white text on a card in the theme's gradient, the page's full width;
- Section 1 (the guidelines: each item an icon, a short title and one line): a white card with its heading on a pill
  in the theme's colour across the card's top edge, and the items in a grid (two columns for four items, otherwise
  three; a short last row is centred), each an icon tile beside its title (bold Indigo) and its line. The icon (a
  Tabler line icon in the theme's colour, icons.py) is the Content agent's pick for the item, or one found from the
  item's words (icons.pick_icons);
- Section 2 (the guidelines: each item a bold label and one line): a card in the theme's colours (from its first
  colour to halfway along its gradient, Theme.deep, so the checks stand out), its heading in white over a short Green
  bar, and the items in two columns, each a Green check icon beside the item ("Label:" bold, then its line);
- the footer (the guidelines: a one-line call to action and dynatechconsultancy.com): a white card with a "Next
  Step" block in the theme's gradient on its left, its right side pointed like an arrow, and beside it the call to
  action over the website.

Only one-pagers in the guidelines' structure get this page (is_guidelines_one_pager); the 18 Dec one-pagers (four
sections, no introduction) keep the post design of post_design.py.

The page is the version's background (a soft diagonal tint with the hero picture in its frame); every other part
is a layer, so the canvas window can move, resize or delete each one, and render_layers draws them. Each image gets
a colour theme (THEMES), one the post's other images do not use yet (choose_theme), so a post's versions are easy to
tell apart.

Fitting (plan_one_pager): the text is as large as the page allows. Every part is built at a scale from 1.2 down to
0.72 (_SCALES; short content gets larger text rather than a hole above the footer, user 21 Dec 2026), body text
never below 14 px, and the largest scale at which everything fits is used. The room left over is spread evenly
between the parts and the footer ends on the bottom margin. When nothing fits even at the smallest scale, items are
left out one at a time (the last item of the section with more, never below three a section; plan.left_out says
which); as a last resort the parts above the footer are cut where the footer starts.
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
from typing import Iterable, Iterator

from PIL import Image

from scope_judge.scope import ALL_PRODUCTS

from . import compositor as cp
from . import styled_text as st
from .icons import CHECK, pick_icons
from .icons import paths as icon_paths
from .post_design import (
    _Block,
    _column,
    _fit_box,
    _framed,
    _image_px,
    _offset,
    _picture_size,
    _to_fractions,
    post_text,
    split_title,
)
from .styled_text import BLUE, GREEN, INDIGO, INK, WHITE

ONE_PAGER_SIZE = (1080, 1350)
DESIGN_PREFIX = "one_pager-"
ALL_CORNERS = ("tl", "tr", "br", "bl")


# --- Colour themes ---------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Theme:
    key: str
    start: str  # the gradient cards' first colour (top left)
    end: str  # their second colour (bottom right)
    accent: str  # Section 1's heading pill and icons, the footer block
    wash: str  # the page's soft tint (bottom right; the page is white at the top left)

    @property
    def design(self) -> str:
        return DESIGN_PREFIX + self.key

    @property
    def tint(self) -> str:
        """The accent colour faintly on white: the icon tiles."""
        return _mix(self.accent, 0.12)

    @property
    def edge(self) -> str:
        """A white card's outline."""
        return _mix(self.accent, 0.2)

    @property
    def deep(self) -> str:
        """Section 2 card's second colour: halfway along the gradient, so its Green checks stand out (3:1 or more)
        on all of the card."""
        return _blend(self.start, self.end, 0.5)


def _blend(first: str, second: str, share: float) -> str:
    """`share` of the way from `first` to `second`, as "#rrggbb"."""
    a, b = st._rgb(first, INDIGO), st._rgb(second, INDIGO)
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * share) for x, y in zip(a, b))


def _mix(colour: str, share: float) -> str:
    """`colour` at `share` on white, as "#rrggbb"."""
    r, g, b = st._rgb(colour, INDIGO)
    return "#%02x%02x%02x" % tuple(round(255 - (255 - c) * share) for c in (r, g, b))


# From the brand book: Indigo with the secondary blue #1870B8 or violet #682879; white text reads at 4.5:1 or more
# on every one of these colours.
THEMES = {
    "blue": Theme("blue", start=INDIGO, end="#1870B8", accent="#1870B8", wash="#E4EEF9"),
    "violet": Theme("violet", start=INDIGO, end="#682879", accent="#682879", wash="#EEE7F4"),
    "indigo": Theme("indigo", start="#1B2550", end=INDIGO, accent=INDIGO, wash="#E6E9F3"),
}


def choose_theme(used: Iterable[str] = (), rng: random.Random | None = None) -> Theme:
    """A theme for a new image: one the post's other images (`used`: their design keys) use least, at random among
    those."""
    rng = rng or random.Random()
    counts = Counter(key[len(DESIGN_PREFIX):] for key in used
                     if isinstance(key, str) and key.startswith(DESIGN_PREFIX))
    fewest = min(counts[key] for key in THEMES)
    return THEMES[rng.choice([key for key in THEMES if counts[key] == fewest])]


# --- What the page says ----------------------------------------------------------------------------------------------

def _s(value) -> str:
    return " ".join(str(value or "").split())


# The products a Title may name (Marketing's product list, scope_judge/scope.py): names of two or more words and the
# distinctive one-word names; plain words such as "Sales" or "Finance" are too often ordinary words in a Title. A name
# may come after "Microsoft", "Dynamics 365" or "Azure" ("Dynamics 365 Field Service", "Microsoft Fabric").
_ONE_WORD_PRODUCTS = {"Fabric", "Dataverse", "OneLake", "Lakehouse"}
_MORE_PRODUCTS = ("Dynamics 365", "Power Platform", "Application Insights")
_PRODUCT_NAMES = sorted(
    {re.sub(r"\s*\(.*?\)", "", name) for name in ALL_PRODUCTS if len(name.split()) > 1 or name in _ONE_WORD_PRODUCTS}
    | set(_MORE_PRODUCTS), key=len, reverse=True)
_PRODUCT_RE = re.compile(
    r"(?<![\w-])(?:Microsoft\s+)?(?:(?:Dynamics\s+365|Azure)\s+)?(?:"
    + "|".join(re.escape(name).replace(r"\ ", r"\s+") for name in _PRODUCT_NAMES) + r")(?![\w-])")


def product_highlights(headline: str, product: str = "") -> list[str]:
    """The product names in a Title, to draw in the accent colour: the version's own product name when the Title
    has it, and every name from Marketing's product list (longest first, so "Dynamics 365 Field Service" rather than
    "Field Service")."""
    found = [product] if product and product.lower() in headline.lower() else []
    for match in _PRODUCT_RE.finditer(headline):
        phrase = " ".join(match.group(0).split())
        if not any(phrase.lower() in f.lower() for f in found):
            found.append(phrase)
    return found


@dataclass(frozen=True)
class Section:
    title: str
    items: tuple[str, ...]
    icons: tuple[str, ...] = ()


@dataclass(frozen=True)
class OnePagerText:
    headline: str = ""
    subheadline: str = ""
    label: str = ""
    intro: str = ""
    sections: tuple[Section, ...] = ()
    cta: str = ""
    contact: str = ""
    product: str = ""  # the official product name the Content agent gave, when the version has one


def _sections(graphic: dict | None) -> list[dict]:
    return [sec for sec in (graphic or {}).get("sections") or [] if isinstance(sec, dict)]


def is_guidelines_one_pager(graphic: dict | None) -> bool:
    """True for a one-pager in Marketing's guidelines structure: an introduction and two sections of at least three
    items each (the 18 Dec one-pagers have four sections and no introduction)."""
    sections = _sections(graphic)
    return (bool(_s((graphic or {}).get("intro"))) and len(sections) == 2
            and all(len([b for b in sec.get("bullets") or [] if _s(b)]) >= 3 for sec in sections))


def one_pager_text(graphic: dict | None, image_text: str = "", label: str = "") -> OnePagerText:
    """What the page says: the Title and Subtitle from the version's image_text (the Edit agent and a hand edit change
    image_text, never the graphic), else from its graphic (post_design.post_text); the rest from the graphic."""
    g = graphic or {}
    base = post_text(g, image_text, label)
    sections = tuple(
        Section(_s(sec.get("title")), tuple(_s(b) for b in sec.get("bullets") or [] if _s(b)),
                tuple(_s(i) for i in sec.get("icons") or []))  # in step with the items; "" for no pick
        for sec in _sections(g)
    )
    return OnePagerText(headline=base.headline, subheadline=base.subheadline, label=base.label,
                        intro=_s(g.get("intro")), sections=sections, cta=base.cta, contact=base.contact,
                        product=_s(g.get("product_name")))


# --- The plan --------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class OnePagerPlan:
    theme: Theme
    layers: list[dict]  # z-order: shapes, then text, then the logo
    frame: dict  # where the hero picture goes: x, y, width, height (fractions of the page), corners, radius
    picture_size: tuple[int, int]  # the picture to ask the image model for: the frame's shape
    size: tuple[int, int]
    scale: float  # the text's scale used (1.0: the sizes below; short content gets up to 1.2)
    left_out: list[str] = field(default_factory=list)


# Sizes in px on a 1080 px wide page. Text sizes and the gaps between parts are multiplied by the scale; the margins,
# the logo and the hero's width are not.
_MARGIN = 44
_GUTTER = 36  # between the text and the hero
_HERO_SHARE = 0.40  # the hero's width, share of the page width
_LOGO_W, _LOGO_H = 400, 44
_TITLE, _SUB, _LABEL, _INTRO = 50, 21, 14, 19
_PILL, _ITEM, _ICON_TILE = 20, 17, 46
_ICON_SHARE = 0.56  # the icon's size, share of its tile
_SECTION, _CHECK = 22, 24  # Section 2's heading; its check icons
_STEP, _CTA, _WEB = 24, 19, 17  # the footer: "Next Step", the call to action, the website
_STEP_W = 230  # the "Next Step" block's width, its point included
STEP_TEXT = "Next Step"
WEBSITE = "dynatechconsultancy.com"  # the footer's website when the version has no contact line (llm_client.WEBSITE)
_ITEM_LEAD_RE = re.compile(r"^(.{2,60}?):\s+(\S.*)$")
_GAP = 28  # between the parts of the page
_MAX_EXTRA = 36  # room left over is spread between the parts, at most this much more per gap
_MIN_TEXT = 14  # body text never smaller (the Introduction, the items, the footer)
_MIN_ITEMS = 3  # items are left out (last first, from the longer section) down to this many a section
# 1.2 down to 0.72: short content gets larger text rather than a hole above the footer (user, 21 Dec 2026)
_SCALES = tuple(round(1.2 - 0.02 * i, 2) for i in range(25))
_HERO_RADIUS = 0.026  # share of the page's shorter side
_PICTURE_RATIOS = (1.0, 1.5)  # the image model's square and 3:2 pictures (post_design.PICTURE_SIZES)
_HERO_TRIM = 0.10  # inside post_design._MAX_TRIM, so the picture always fills its frame


def _hero_height(width: float, wanted: float) -> int:
    """The hero frame's height: as close to `wanted` (the text beside it) as a frame allows that a square or 3:2
    picture fills with at most _HERO_TRIM of it cut off."""
    best: int | None = None
    for ratio in _PICTURE_RATIOS:  # whole pixels inside each range, so rounding never leaves it
        low = math.ceil(width * (1 - _HERO_TRIM) / ratio)
        high = math.floor(width / ((1 - _HERO_TRIM) * ratio))
        height = min(max(round(wanted), low), high)
        if best is None or abs(height - wanted) < abs(best - wanted):
            best = height
    return best


class _Page:
    """Lays the page out in pixels at one scale; blocks hold pixel boxes from their own top-left corner."""

    def __init__(self, size: tuple[int, int], font: Path, theme: Theme, scale: float):
        self.w, self.h = size
        self.k = size[0] / 1080
        self.scale = scale
        self.font = font
        self.theme = theme
        self.too_wide: set[str] = set()  # the styles of texts with a word wider than their box

    def px(self, value: float) -> int:
        """A fixed size (margins, the logo)."""
        return round(value * self.k)

    def sp(self, value: float) -> int:
        """A size that follows the text's scale."""
        return max(1, round(value * self.k * self.scale))

    def tx(self, value: float) -> int:
        """A body text size: it follows the scale, never below _MIN_TEXT."""
        return max(self.px(_MIN_TEXT), self.sp(value))

    def text(self, style: str, text: str, x: float, y: float, width: float, size: int, color: str,
             accent: str | None = None, highlight: Iterable[str] = ()) -> dict:
        highlight = tuple(highlight)
        extent = st.measure(text, style, int(width), size, self.font, highlight)
        if extent.width > int(width) + 1:
            self.too_wide.add(style)
        layer = {"id": str(uuid.uuid4()), "type": "text", "style": style, "x": x, "y": y, "width": int(width),
                 "height": int(extent.height) + 2, "text": text, "size": size, "color": color}
        if accent:
            layer["accent"] = accent
        if highlight:
            layer["highlight"] = list(highlight)
        return layer

    def shape(self, name: str, x: float, y: float, width: float, height: float, color: str,
              corners: Iterable[str] = ALL_CORNERS, radius_px: float = 0.0) -> dict:
        return {"id": str(uuid.uuid4()), "type": "shape", "name": name, "x": x, "y": y, "width": width,
                "height": height, "color": color, "corners": list(corners),
                "radius": radius_px / min(self.w, self.h)}

    def icon(self, name: str, x: float, y: float, side: float, color: str) -> dict:
        """An icon layer; it carries its paths, so it draws the same however the icon set changes later."""
        return {"id": str(uuid.uuid4()), "type": "icon", "icon": name, "paths": icon_paths(name), "x": x, "y": y,
                "width": side, "height": side, "color": color}

    def _chip(self, name: str, style: str, text: str, width: float, size: int, pad_x: int, pad_y: int,
              fill: str, color: str, corners: Iterable[str], radius_px: float) -> _Block:
        """Text on a shape just large enough for it, its capitals centred top to bottom (descenders reach into the
        lower padding)."""
        inner = max(1, int(width) - 2 * pad_x)
        extent = st.measure(text, style, inner, size, self.font)
        chip_w = min(width, math.ceil(extent.width) + 2 * pad_x + 2)
        layer = self.text(style, text, pad_x, pad_y, chip_w - 2 * pad_x, size, color)
        chip_h = round(extent.height - st.descent(style, size, self.font) + 2 * pad_y)
        return _Block(chip_h, [self.shape(name, 0, 0, chip_w, chip_h, fill, corners, min(radius_px, chip_h / 2)),
                               layer])

    # --- The top -----------------------------------------------------------------------------------------------------

    def logo(self, logo: tuple[str, tuple[int, int] | None] | None, width: float) -> _Block | None:
        if logo is None:
            return None
        link, logo_px = logo
        lw, lh = _fit_box(logo_px, min(width, self.px(_LOGO_W)), self.px(_LOGO_H), (self.px(_LOGO_W), self.px(40)))
        return _Block(lh, [{"id": str(uuid.uuid4()), "type": "logo", "x": 0, "y": 0, "width": lw, "height": lh,
                            "asset_link": link}])

    def label(self, text: str, width: float) -> _Block | None:
        if not text:
            return None
        size = self.sp(_LABEL)
        return self._chip("Label", "label", text, width, size, round(size * 0.8), round(size * 0.55), GREEN,
                          INDIGO, ("tl", "br"), self.sp(8))

    def title(self, headline: str, width: float, product: str = "") -> _Block | None:
        """The Title in Indigo with the products it names in Curious Blue; a Title that names none is split in two
        colours, the first part in Curious Blue (split_title)."""
        if not headline:
            return None
        highlight = product_highlights(headline, product)
        layer = self.text("title", headline if highlight else split_title(headline), 0, 0, width, self.sp(_TITLE),
                          INDIGO, BLUE, highlight)
        return _Block(layer["height"] - 2, [layer])

    def subtitle(self, text: str, width: float) -> _Block | None:
        if not text:
            return None
        size = self.sp(_SUB)
        return self._chip("Subtitle pill", "sub", text, width, size, round(size * 0.85), round(size * 0.62), WHITE,
                          INK, ALL_CORNERS, self.sp(24))

    def top(self, text: OnePagerText, logo, inner_w: float) -> tuple[_Block, tuple[float, float, float, float]]:
        """The logo, label, Title and Subtitle on the left, and the hero frame (x, y, width, height from the block's
        top-left corner) on the right. The Title group sits in the middle of the room under the logo when the hero is
        taller than the text."""
        hero_w = round(_HERO_SHARE * self.w)
        left_w = inner_w - hero_w - self.px(_GUTTER)
        head = self.logo(logo, left_w)
        label = self.label(text.label, left_w)
        group = _column([(label, 0), (self.title(text.headline, left_w, text.product), self.sp(16)),
                         (self.subtitle(text.subheadline, left_w), self.sp(24))])
        below = (head.height + self.sp(44)) if head else 0.0
        left_h = below + (group.height if group else 0.0)
        hero_h = _hero_height(hero_w, left_h)
        height = max(left_h, hero_h)
        layers = list(head.layers) if head else []
        if group is not None:
            layers += _offset(group.layers, 0, below + (height - below - group.height) / 2)
        return _Block(height, layers), (inner_w - hero_w, 0.0, hero_w, hero_h)

    # --- The Introduction --------------------------------------------------------------------------------------------

    def gradient_card(self, name: str, width: float, height: float) -> dict:
        card = self.shape(name, 0, 0, width, height, self.theme.start, ALL_CORNERS, self.sp(22))
        card["color_to"] = self.theme.end
        return card

    def intro(self, text: str, width: float) -> _Block | None:
        """White text on a card in the theme's gradient, the page's full width."""
        if not text:
            return None
        size = self.tx(_INTRO)
        pad_x, pad_y = self.sp(32), self.sp(26)
        layer = self.text("lead_in", text, pad_x, pad_y, width - 2 * pad_x, size, WHITE)
        visible = layer["height"] - 2 - st.descent("lead_in", size, self.font)
        height = round(visible + 2 * pad_y)
        return _Block(height, [self.gradient_card("Introduction card", width, height), layer])

    # --- Section 1 ---------------------------------------------------------------------------------------------------

    def item_text(self, item: str) -> str:
        """An item as its short title and its line, one per paragraph ("Late detection: Waiting..." ->
        "Late detection" / "Waiting..."); an item with no title is all one paragraph."""
        lead = _ITEM_LEAD_RE.match(item)
        return f"{lead[1].strip()}\n{lead[2].strip()}" if lead else item

    def icon_items(self, section: Section, width: float) -> _Block | None:
        """Section 1: a white card, its heading on a pill across the card's top edge, and the items in a grid."""
        if not section.items:
            return None
        pill = self._chip("Section 1 heading", "pill", section.title, width * 0.8, self.sp(_PILL), self.sp(26),
                          self.sp(12), self.theme.accent, WHITE, ALL_CORNERS, self.sp(30)) if section.title else None
        overhang = pill.height / 2 if pill else 0.0
        pad_x, pad_top, pad_bottom = self.sp(28), overhang + self.sp(26), self.sp(26)
        count = len(section.items)
        columns = 2 if count == 4 else min(3, count)
        gap_x, gap_y = self.sp(24), self.sp(24)
        cell_w = (width - 2 * pad_x - (columns - 1) * gap_x) / columns
        tile = self.sp(_ICON_TILE)
        glyph = tile * _ICON_SHARE
        text_x = tile + self.sp(14)
        cells: list[_Block] = []
        for i, (item, name) in enumerate(zip(section.items, pick_icons(section.items, section.icons))):
            layer = self.text("item", self.item_text(item), text_x, 0, cell_w - text_x, self.tx(_ITEM), INK,
                              INDIGO)
            tile_layer = self.shape(f"Section 1 icon tile {i + 1}", 0, 0, tile, tile, self.theme.tint,
                                    ALL_CORNERS, tile / 2)
            icon = self.icon(name, (tile - glyph) / 2, (tile - glyph) / 2, glyph, self.theme.accent)
            cells.append(_Block(max(tile, layer["height"] - 2), [tile_layer, layer, icon]))
        layers: list[dict] = []
        y = pad_top
        for start in range(0, count, columns):
            row = cells[start:start + columns]
            row_w = len(row) * cell_w + (len(row) - 1) * gap_x
            x = (width - row_w) / 2  # a short last row is centred
            for cell in row:
                layers += _offset(cell.layers, x, overhang + y)
                x += cell_w + gap_x
            y += max(cell.height for cell in row) + gap_y
        card_h = y - gap_y + pad_bottom
        card = self.shape("Section 1 card", 0, overhang, width, card_h, WHITE, ALL_CORNERS, self.sp(22))
        card["outline"] = self.theme.edge
        out = [card] + layers
        if pill is not None:
            out += _offset(pill.layers, (width - pill.layers[0]["width"]) / 2, 0)
        return _Block(overhang + card_h, out)

    # --- Section 2 ---------------------------------------------------------------------------------------------------

    def benefits(self, section: Section, width: float) -> _Block | None:
        """Section 2: a card in the theme's colours, its heading in white over a short Green bar, and the items in two
        columns (row by row), each a Green check beside its bold label and its line."""
        if not section.items:
            return None
        pad_x, pad_y = self.sp(32), self.sp(28)
        inner = width - 2 * pad_x
        layers: list[dict] = []
        y = float(pad_y)
        if section.title:
            size = self.sp(_SECTION)
            heading = self.text("section", section.title, pad_x, y, inner, size, WHITE)
            y += heading["height"] - 2 - st.descent("section", size, self.font) + self.sp(14)
            bar = self.shape("Section 2 bar", pad_x, y, self.sp(56), self.sp(4), GREEN, ALL_CORNERS, self.sp(2))
            y += bar["height"] + self.sp(24)
            layers += [heading, bar]
        columns, gap_x, gap_y = 2, self.sp(32), self.sp(18)
        column_w = (inner - gap_x) / columns
        size, glyph = self.tx(_ITEM), self.sp(_CHECK)
        text_x = glyph + self.sp(12)
        cap = st.cap_height("benefit", size, self.font)
        last_descent = st.descent("benefit", size, self.font)
        for start in range(0, len(section.items), columns):
            row_h = 0.0
            for j, item in enumerate(section.items[start:start + columns]):
                x = pad_x + j * (column_w + gap_x)
                text = self.text("benefit", item, x + text_x, y, column_w - text_x, size, WHITE)
                check = self.icon(CHECK, x, y + (cap - glyph) / 2, glyph, GREEN)  # centred on the first line
                layers += [text, check]
                row_h = max(row_h, text["height"] - 2)
            y += row_h + gap_y
        height = round(y - gap_y - last_descent + pad_y)
        card = self.shape("Section 2 card", 0, 0, width, height, self.theme.start, ALL_CORNERS, self.sp(22))
        card["color_to"] = self.theme.deep
        return _Block(height, [card] + layers)

    # --- The footer --------------------------------------------------------------------------------------------------

    def footer(self, cta: str, contact: str, width: float) -> _Block:
        """A white card: on its left a "Next Step" block in the theme's gradient with a pointed right side, and beside
        it the call to action (Ink) over the website (Curious Blue), centred top to bottom."""
        website = contact or WEBSITE
        pad_y, gap = self.sp(22), self.sp(8)
        step_w = self.sp(_STEP_W)
        text_x = step_w + self.sp(28)
        text_w = width - text_x - self.sp(28)
        column: list[tuple[dict, float]] = []
        if cta:
            column.append((self.text("footer", cta, text_x, 0, text_w, self.tx(_CTA), INK), 0.0))
        column.append((self.text("website", website, text_x, 0, text_w, self.tx(_WEB), BLUE), gap if cta else 0.0))
        column_h = sum(layer["height"] - 2 + space for layer, space in column) - st.descent("website", self.tx(_WEB),
                                                                                              self.font)
        height = round(max(self.sp(96), column_h + 2 * pad_y))
        y = (height - column_h) / 2
        texts = []
        for layer, space in column:
            y += space
            texts.append({**layer, "y": y})
            y += layer["height"] - 2
        size = self.sp(_STEP)
        depth = min(height * st.POINT_DEPTH, step_w / 2)
        inset = self.sp(16)
        step = self.text("step", STEP_TEXT, inset, 0, step_w - depth - 2 * inset, size, WHITE)
        step["y"] = (height - (step["height"] - 2 - st.descent("step", size, self.font))) / 2
        card = self.shape("Footer card", 0, 0, width, height, WHITE, ALL_CORNERS, self.sp(22))
        card["outline"] = self.theme.edge
        block = self.shape("Next Step block", 0, 0, step_w, height, self.theme.start, ("tl", "bl"), self.sp(22))
        block["color_to"] = self.theme.end
        block["point"] = "right"
        return _Block(height, [card, block, step] + texts)

    # --- The page ----------------------------------------------------------------------------------------------------

    def build(self, text: OnePagerText, logo) -> tuple[bool, list[dict], tuple[float, float, float, float], list[str]]:
        """(fits, layers in px, the hero frame in px, what was cut). The room left over is spread evenly between the
        parts (at most _MAX_EXTRA more per gap) and the footer ends on the bottom margin. When the parts do not fit,
        the ones above the footer are cut where the footer starts (_cut)."""
        margin = self.px(_MARGIN)
        inner_w, inner_h = self.w - 2 * margin, self.h - 2 * margin
        top, (fx, fy, fw, fh) = self.top(text, logo, inner_w)
        sections = list(text.sections) + [Section("", ())] * 2
        body = [block for block in (self.intro(text.intro, inner_w), self.icon_items(sections[0], inner_w),
                                    self.benefits(sections[1], inner_w)) if block is not None]
        foot = self.footer(text.cta, text.contact, inner_w)
        gap = self.sp(_GAP)
        blocks = [top] + body
        room = inner_h - sum(block.height for block in blocks + [foot]) - gap * len(blocks)
        extra = min(room / len(blocks), self.sp(_MAX_EXTRA)) if room > 0 else 0.0
        layers: list[dict] = []
        y = 0.0
        for i, block in enumerate(blocks):
            y += (gap + extra) if i else 0.0
            layers += _offset(block.layers, 0, y)
            y += block.height
        foot_y = inner_h - foot.height
        cut: list[str] = []
        if room < 0:
            layers = _cut(layers, foot_y - gap, cut)
        content = _offset(layers + _offset(foot.layers, 0, foot_y), margin, margin)
        fits = room >= 0 and not self.too_wide
        shapes = [layer for layer in content if layer["type"] == "shape"]
        texts = [layer for layer in content if layer["type"] == "text"]
        images = [layer for layer in content if layer["type"] in ("logo", "asset", "icon")]
        return fits, shapes + texts + images, (fx + margin, fy + margin, fw, fh), cut


def _cut(layers: list[dict], bottom: float, cut: list[str]) -> list[dict]:
    """The layers cut at `bottom` (the last resort, like post_design._inside): a text or a card that runs past it
    ends there (render_styled_text draws the text smaller, inside its box); anything that starts below it is left
    out."""
    out = []
    for layer in layers:
        if layer["y"] + layer["height"] <= bottom:
            out.append(layer)
        elif layer["type"] in ("text", "shape") and layer["y"] < bottom - 8:
            out.append({**layer, "height": bottom - layer["y"]})
            if layer["type"] == "text":
                cut.append(f"the {layer['style']} text (cut short)")
        else:
            cut.append(f"the {layer.get('style') or layer.get('name') or layer['type']} (no room)")
    return out


def _fewer_items(text: OnePagerText) -> Iterator[tuple[OnePagerText, list[str]]]:
    """The text as it is, then with one item fewer at a time (the last item of the section with more; Section 2
    when they have as many), down to _MIN_ITEMS a section; each with what was left out so far."""
    sections = list(text.sections)
    left_out: list[str] = []
    yield text, []
    while True:
        counts = [len(sec.items) if i < 2 else 0 for i, sec in enumerate(sections)]
        if len(counts) < 2 or max(counts[:2]) <= _MIN_ITEMS:
            return
        index = 1 if counts[1] >= counts[0] else 0
        sec = sections[index]
        left_out.append(f'Section {index + 1}, item {len(sec.items)}: "{sec.items[-1]}"')
        sections[index] = replace(sec, items=sec.items[:-1], icons=sec.icons[:len(sec.items) - 1])
        yield replace(text, sections=tuple(sections)), list(left_out)


def plan_one_pager(
    text: OnePagerText,
    theme: Theme,
    *,
    brand_file_link: str | None = None,
    logo_path: Path | None = None,
    size: tuple[int, int] = ONE_PAGER_SIZE,
    font_path: Path | None = None,
) -> OnePagerPlan:
    """The layers of a one-pager page in this theme, where its hero picture goes and what size to ask for (see the
    module notes)."""
    font = font_path or cp.DEFAULT_FONT_PATH
    logo = (brand_file_link, _image_px(logo_path)) if brand_file_link else None
    fits = False
    with st.FONT_LOCK:
        for current, dropped in _fewer_items(text):
            for scale in _SCALES:
                fits, layers, (fx, fy, fw, fh), cut = _Page(size, font, theme, scale).build(current, logo)
                if fits:
                    break
            if fits:
                break
    # Not even then: the last try (the fewest items, the smallest size) as _cut left it.
    left_out = dropped + cut + ([] if fits else ["(still too long at the smallest size)"])
    shapes = [layer for layer in layers if layer["type"] == "shape"]
    if shapes:
        shapes[0]["design"] = theme.design  # the post's next image gets another theme (choose_theme)
    frame = {"x": fx / size[0], "y": fy / size[1], "width": fw / size[0], "height": fh / size[1],
             "corners": list(ALL_CORNERS), "radius": _HERO_RADIUS}
    return OnePagerPlan(theme, _to_fractions(layers, size), frame, _picture_size(fw, fh), size, scale, left_out)


def compose_one_pager_background(picture_png: bytes, plan: OnePagerPlan) -> bytes:
    """The version's background: the page's soft tint with the hero picture in its rounded frame."""
    size = plan.size
    page = st.gradient(size, WHITE, plan.theme.wash)
    picture = Image.open(io.BytesIO(picture_png)).convert("RGB")
    got = st.shape_mask(size, plan.frame)
    if got is not None:
        mask, xy = got
        frame = plan.frame
        full = (max(1, round(frame["width"] * size[0])), max(1, round(frame["height"] * size[1])))
        offset = (xy[0] - round(frame["x"] * size[0]), xy[1] - round(frame["y"] * size[1]))
        fitted = _framed(picture, full)
        page.paste(fitted.crop((offset[0], offset[1], offset[0] + mask.width, offset[1] + mask.height)), xy, mask)
    out = io.BytesIO()
    page.save(out, format="PNG")
    return out.getvalue()
