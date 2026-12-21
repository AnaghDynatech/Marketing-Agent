"""Places a brand asset (e.g. the company logo) onto a generated image with
plain image compositing - no AI model ever sees or touches the asset's
pixels, so it can't redraw, reinterpret or hallucinate a version of it. The
only operations applied are a straightforward, non-destructive resize
(Lanczos resampling, never upscaled) and a paste at a fixed position - the
same thing any design tool does when you place a logo on a canvas.
"""
from __future__ import annotations

import io
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageStat

try:
    import uharfbuzz as _hb  # text shaping (kerning) - see _pen_offsets
except ImportError:  # pragma: no cover - listed in requirements.txt; without it text is drawn unkerned
    _hb = None

Position = str  # "top-left" | "top-right" | "bottom-left" | "bottom-right"


def composite_logo(
    base_png_bytes: bytes,
    logo_path: Path,
    *,
    max_logo_width: int = 320,
    padding: int = 28,
    position: Position = "top-left",
) -> bytes:
    base = Image.open(io.BytesIO(base_png_bytes)).convert("RGBA")
    logo = Image.open(logo_path).convert("RGBA")

    # Never upscale past the asset's real size - only shrink to fit.
    scale = min(1.0, max_logo_width / logo.width)
    new_size = (max(1, int(logo.width * scale)), max(1, int(logo.height * scale)))
    logo_resized = logo.resize(new_size, Image.LANCZOS)

    # Pasted directly onto whatever the generated image already has there -
    # no manufactured backing plate behind it. A plate would itself be a
    # second, different-toned patch on top of the background, which is
    # exactly the "logo sits in its own box" look this is meant to avoid.
    # The logo's own transparency (verified real, not a flat background
    # baked into the file) is what makes this safe - it lets whatever
    # background/gradient the image already has show through everywhere
    # except the logo's own ink. Legibility against the background is the
    # Image Prompt agent's job (see its system prompt): it's told to keep
    # this specific area light enough for a dark logo to read clearly.
    if position == "top-right":
        xy = (base.width - logo_resized.width - padding, padding)
    elif position == "bottom-right":
        xy = (base.width - logo_resized.width - padding, base.height - logo_resized.height - padding)
    elif position == "bottom-left":
        xy = (padding, base.height - logo_resized.height - padding)
    else:  # "top-left"
        xy = (padding, padding)

    base.paste(logo_resized, xy, logo_resized)

    out = io.BytesIO()
    base.convert("RGB").save(out, format="PNG")
    return out.getvalue()


# Raster formats Pillow can open and paste byte-for-byte. An SVG (or a font,
# or anything else in the assets table) cannot go through this path - Pillow
# has no SVG renderer - so those assets are stored and served for reference/
# manual use only, never auto-composited onto a generated image.
RASTER_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "bmp", "gif"}


def composite_asset(
    base_png_bytes: bytes,
    asset_path: Path,
    *,
    max_width: int = 140,
    padding: int = 28,
    position: Position = "bottom-right",
) -> bytes:
    """Same guarantee as composite_logo (pure Pillow paste, no AI model
    involved) for any other raster brand asset - a partner badge, an icon -
    placed smaller and in a different corner so it doesn't compete with the
    main logo."""
    return composite_logo(base_png_bytes, asset_path, max_logo_width=max_width, padding=padding, position=position)


def has_real_transparency(png_bytes: bytes) -> bool:
    """True if the image has an alpha channel with genuine variation AND at
    least one corner is meaningfully transparent - used to catch
    generate_sticker results that came back fully opaque (a solid square)
    despite requesting background="transparent", confirmed live to happen
    non-deterministically on this deployment. A uniform alpha channel (all
    255, or all some other constant) is never real transparency, even if
    some corner happens to read below the threshold."""
    img = Image.open(io.BytesIO(png_bytes))
    if img.mode != "RGBA":
        return False
    alpha = img.split()[-1]
    lo, hi = alpha.getextrema()
    if hi - lo <= 4:
        return False
    w, h = img.size
    corners = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    return any(alpha.getpixel(corner) < 200 for corner in corners)


def remove_background_naive(png_bytes: bytes, tolerance: int = 30) -> bytes:
    """Last-resort fallback for generate_sticker when the model's own
    background="transparent" request didn't come back with real alpha even
    after a retry: a simple flood fill from the four corners, removing any
    pixel connected to a corner whose color is close enough to that
    corner's. Cruder than a real segmentation model, but strictly better
    than pasting a solid opaque square - never silently returned without
    checking has_real_transparency on the result first (see
    VisualAgent.generate_sticker)."""
    from collections import deque

    img = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    width, height = img.size
    pixels = img.load()
    corner_color = pixels[0, 0][:3]
    tolerance_sq = tolerance * tolerance * 3

    visited = bytearray(width * height)
    queue: deque[tuple[int, int]] = deque()
    for cx, cy in ((0, 0), (width - 1, 0), (0, height - 1), (width - 1, height - 1)):
        idx = cy * width + cx
        if not visited[idx]:
            visited[idx] = 1
            queue.append((cx, cy))

    while queue:
        x, y = queue.popleft()
        r, g, b, a = pixels[x, y]
        diff = (r - corner_color[0]) ** 2 + (g - corner_color[1]) ** 2 + (b - corner_color[2]) ** 2
        if diff > tolerance_sq:
            continue
        pixels[x, y] = (r, g, b, 0)
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nx, ny = x + dx, y + dy
            if 0 <= nx < width and 0 <= ny < height:
                idx = ny * width + nx
                if not visited[idx]:
                    visited[idx] = 1
                    queue.append((nx, ny))

    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def paste_sticker_bytes(original_png_bytes: bytes, sticker_png_bytes: bytes, mask_png_bytes: bytes) -> bytes:
    """Pastes a standalone image - a real uploaded brand asset's file, or an
    AI-generated `background="transparent"` sticker - into the user's canvas
    selection: resized to fit the selection's bounding box (preserving
    aspect ratio, centered, never upscaled past its own resolution), using
    the SOURCE IMAGE'S OWN alpha channel directly as the paste mask. This is
    correct for both callers because each guarantees real, meaningful
    transparency: an uploaded asset file, or a generation made with
    `background="transparent"` (confirmed live to return genuine alpha, not
    a flattened checkerboard) - unlike the old masked-edit approach this
    replaced, there's no "did the model actually paint here" guessing
    needed, since nothing is composited into the real picture by the model.
    """
    original = Image.open(io.BytesIO(original_png_bytes)).convert("RGBA")
    sticker = Image.open(io.BytesIO(sticker_png_bytes)).convert("RGBA")
    mask = Image.open(io.BytesIO(mask_png_bytes)).convert("RGBA")

    # Trim the sticker's own transparent margins first - a subject drawn
    # small within a large mostly-empty canvas must fit the selection based
    # on the SUBJECT's own size, not the whole (mostly-transparent) canvas,
    # otherwise it gets scaled down far more than it needs to be.
    sticker_bbox = sticker.split()[-1].getbbox()
    if sticker_bbox is not None:
        sticker = sticker.crop(sticker_bbox)

    bbox = mask.split()[-1].getbbox() or (0, 0, original.width, original.height)
    x0, y0, x1, y1 = bbox
    box_w, box_h = x1 - x0, y1 - y0

    scale = min(1.0, box_w / sticker.width, box_h / sticker.height)
    new_size = (max(1, int(sticker.width * scale)), max(1, int(sticker.height * scale)))
    sticker_resized = sticker.resize(new_size, Image.LANCZOS)

    paste_x = x0 + (box_w - new_size[0]) // 2
    paste_y = y0 + (box_h - new_size[1]) // 2

    result = original.copy()
    result.paste(sticker_resized, (paste_x, paste_y), sticker_resized)
    out = io.BytesIO()
    result.convert("RGB").save(out, format="PNG")
    return out.getvalue()


def paste_matched_asset(original_png_bytes: bytes, asset_path: Path, mask_png_bytes: bytes) -> bytes:
    """Pastes a real, already-uploaded brand asset's actual pixels directly
    into the user's canvas selection - used when the edit prompt names a
    known asset (see app.routers.content._find_asset_for_prompt), so it's
    placed exactly, not regenerated/hallucinated by the image model."""
    return paste_sticker_bytes(original_png_bytes, asset_path.read_bytes(), mask_png_bytes)


# ---------------------------------------------------------------------------
# Fill mode: a real images.edit call that sees the original image and edits
# only the selection, blending into the surrounding picture - as opposed to
# sticker mode above, which generates an isolated object and composites it
# with no model awareness of the original image at all. See
# visual_agent.visual_client.VisualAgent.fill_region.
# ---------------------------------------------------------------------------


def image_size(png_bytes: bytes) -> tuple[int, int]:
    return Image.open(io.BytesIO(png_bytes)).size


def region_is_blank(
    png_bytes: bytes, edit_mask_png_bytes: bytes, *, transparent_means_edit: bool = True, tolerance: int = 4
) -> bool:
    """True if every pixel WITHIN the edited region (per the mask's own
    polarity) is near enough the same single color - a solid black/white
    patch confined to just the edited area. Confirmed live this deployment
    can return exactly that (a black square only where the mask said to
    edit, with the rest of the image completely normal) - a whole-image
    check (is_blank_image) can't catch it, since the picture as a whole is
    clearly not blank. `transparent_means_edit=True` matches images.edit's
    own mask polarity (see invert_selection_mask); pass False to check
    against a selection mask in this app's own opaque-means-selected
    convention instead."""
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    mask = Image.open(io.BytesIO(edit_mask_png_bytes)).convert("RGBA")
    if mask.size != img.size:
        mask = mask.resize(img.size, Image.NEAREST)
    alpha = mask.split()[-1]
    region = alpha.point(lambda p: 255 if (p < 128) == transparent_means_edit else 0)
    if region.getbbox() is None:
        return False  # nothing selected - nothing to validate
    stat = ImageStat.Stat(img, mask=region)
    return all((hi - lo) <= tolerance for lo, hi in stat.extrema)


def invert_selection_mask(selection_mask_png_bytes: bytes) -> bytes:
    """Converts a canvas selection mask (opaque = selected - the convention
    used everywhere else in this app) into the polarity images.edit actually
    expects for a fill/inpaint call: fully transparent = the area to edit,
    opaque = keep unchanged (per Azure's documented mask semantics for this
    endpoint - the OPPOSITE of the sticker-mode convention elsewhere in this
    module). Kept as its own small, directly-tested function rather than a
    polarity flip buried inline, since getting this backwards silently edits
    the wrong 99% of the image."""
    selection = Image.open(io.BytesIO(selection_mask_png_bytes)).convert("RGBA")
    selected_alpha = selection.split()[-1]
    inverted_alpha = selected_alpha.point(lambda p: 0 if p > 127 else 255)
    out_mask = Image.new("RGBA", selection.size, (255, 255, 255, 0))
    out_mask.putalpha(inverted_alpha)
    out = io.BytesIO()
    out_mask.save(out, format="PNG")
    return out.getvalue()


def nearest_supported_size(width: int, height: int, supported_sizes: list[tuple[int, int]]) -> tuple[int, int]:
    """Picks the supported (w, h) whose aspect ratio is closest to the given
    image's own - the one place this rule lives, so the fill endpoint and
    its tests never duplicate the choice."""
    aspect = width / height
    return min(supported_sizes, key=lambda size: abs((size[0] / size[1]) - aspect))


def letterbox_to_size(
    image_png_bytes: bytes, mask_png_bytes: bytes, target_size: tuple[int, int]
) -> tuple[bytes, bytes, tuple[int, int, int, int]]:
    """Pads `image_png_bytes`/`mask_png_bytes` (same original size) onto a
    `target_size` canvas, centered, for when the original size isn't one
    images.edit accepts. Shrinks first (preserving aspect, Lanczos for the
    image / nearest-neighbour for the mask to keep its edges hard) if the
    original doesn't already fit within `target_size`. Returns the padded
    image bytes, padded mask bytes, and the crop box (left, top, right,
    bottom) that restores the original region afterward (see crop_back).
    Image padding is opaque black; mask padding is opaque (never selected -
    matches invert_selection_mask's "opaque = unchanged" polarity).
    """
    image = Image.open(io.BytesIO(image_png_bytes)).convert("RGB")
    mask = Image.open(io.BytesIO(mask_png_bytes)).convert("RGBA")
    target_w, target_h = target_size

    scale = min(1.0, target_w / image.width, target_h / image.height)
    if scale < 1.0:
        new_size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        image = image.resize(new_size, Image.LANCZOS)
        mask = mask.resize(new_size, Image.NEAREST)

    offset_x = max(0, (target_w - image.width) // 2)
    offset_y = max(0, (target_h - image.height) // 2)

    padded_image = Image.new("RGB", target_size, (0, 0, 0))
    padded_image.paste(image, (offset_x, offset_y))
    padded_mask = Image.new("RGBA", target_size, (255, 255, 255, 255))
    padded_mask.paste(mask, (offset_x, offset_y))

    crop_box = (offset_x, offset_y, offset_x + image.width, offset_y + image.height)

    img_out = io.BytesIO()
    padded_image.save(img_out, format="PNG")
    mask_out = io.BytesIO()
    padded_mask.save(mask_out, format="PNG")
    return img_out.getvalue(), mask_out.getvalue(), crop_box


def crop_back(png_bytes: bytes, crop_box: tuple[int, int, int, int]) -> bytes:
    """Inverse of letterbox_to_size - crops the padded result back to the
    original image's own region."""
    img = Image.open(io.BytesIO(png_bytes))
    cropped = img.crop(crop_box)
    out = io.BytesIO()
    cropped.save(out, format="PNG")
    return out.getvalue()


def is_blank_image(png_bytes: bytes, tolerance: int = 4) -> bool:
    """True if every pixel is (near enough) the same single color - a solid
    black/white/gray square, the thing a broken image.edit response can
    come back as. Used so a degenerate result is never pasted or returned
    to the user silently as if it were real content."""
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    extrema = img.getextrema()
    return all((hi - lo) <= tolerance for lo, hi in extrema)


def composite_fill(
    original_png_bytes: bytes,
    generated_png_bytes: bytes,
    selection_mask_png_bytes: bytes,
    *,
    dilate_px: int = 3,
    blur_px: int = 3,
) -> bytes:
    """Blends `generated_png_bytes` (the model's edited result, same
    selection-mask semantics as `selection_mask_png_bytes` - opaque =
    selected) over `original_png_bytes`, guaranteeing pixels outside a small
    feather band around the selection are byte-identical to the original -
    the model's own result is never trusted to leave the rest of the image
    alone, matching every other compositing function in this module.

    Soft mask construction: the binary selection is dilated by `dilate_px`
    (grows the fully-blended region slightly so the model's edit isn't
    clipped right at the selection edge) then blurred by `blur_px` for a
    soft transition - anything below a small threshold afterward is hard-
    zeroed so the "outside the feather band" guarantee is exact, not just
    approximately true (a Gaussian blur's tail never reaches exactly zero
    on its own).
    """
    original = Image.open(io.BytesIO(original_png_bytes)).convert("RGB")
    generated = Image.open(io.BytesIO(generated_png_bytes)).convert("RGB")
    if generated.size != original.size:
        generated = generated.resize(original.size, Image.LANCZOS)

    selection = Image.open(io.BytesIO(selection_mask_png_bytes)).convert("RGBA")
    alpha = selection.split()[-1]
    if alpha.size != original.size:
        alpha = alpha.resize(original.size, Image.LANCZOS)
    binary = alpha.point(lambda p: 255 if p > 127 else 0)

    dilate_size = max(1, dilate_px * 2 + 1)
    dilated = binary.filter(ImageFilter.MaxFilter(dilate_size))
    soft = dilated.filter(ImageFilter.GaussianBlur(blur_px))
    soft = soft.point(lambda p: 0 if p < 8 else p)

    result = Image.composite(generated, original, soft)
    out = io.BytesIO()
    result.save(out, format="PNG")
    return out.getvalue()


# ---------------------------------------------------------------------------
# Layers: text/logo/asset placed by plain Pillow code instead of baked into
# the image by the model - see the "layers" feature plan. Array order of a
# layers list IS z-order (index 0 at the back); every function here is a
# pure, deterministic transform (no AI call), which is what makes moving,
# resizing, deleting or reordering a layer instant and free.
# ---------------------------------------------------------------------------

DEFAULT_FONT_PATH = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Inter-Variable.ttf"
_HEADLINE_COLOR = (26, 26, 46, 255)  # near-black navy - legible on the frosted glass header panel

PANEL_DEFAULT_CORNERS = ["tr", "br"]  # a glass panel with no corners given: square on the left, rounded on the right


# --- Text layout -----------------------------------------------------------
# Spacing between letters comes from HarfBuzz (the text-shaping engine
# browsers use), not from Pillow: Pillow's own layout on a normal install
# (no libraqm) applies no kerning, so pairs like "AV", "To" and "Ty" were
# drawn with visible gaps (17 Dec 2026). Vertical placement uses the font's
# real measurements, so the tops of the capitals sit exactly on the box's
# top edge and every line is the same distance apart.

_HEADLINE_WEIGHT = 700
_SUPPORT_WEIGHT = 400
_SUPPORT_SCALE = 0.55  # supporting line size as a share of the headline size
_HEADLINE_LEADING = 1.18  # baseline to baseline, as a multiple of the font size
_SUPPORT_LEADING = 1.4
_HEADLINE_TO_SUPPORT_GAP = 0.6  # headline descenders to supporting capitals, x supporting size
# Optical size follows the text's size as people see it: a post image is shown
# at roughly half its pixel width in the LinkedIn feed.
_OPTICAL_SIZE_PER_PIXEL = 0.5
# Glyphs stay one per character, so each character can be placed on its own.
_NO_LIGATURES = {"liga": False, "clig": False, "dlig": False, "calt": False}
_AXIS_TAGS = {b"Weight": "wght", b"Optical size": "opsz", b"Optical Size": "opsz"}


@dataclass(frozen=True)
class _Face:
    """A font at one size and weight, plus the exact variation values set on
    it, so HarfBuzz (spacing) and Pillow (drawing) use the same glyphs."""

    font: ImageFont.FreeTypeFont
    path: str
    size: int
    variations: tuple[tuple[str, float], ...]


@dataclass(frozen=True)
class _PlacedLine:
    text: str
    face: _Face
    baseline: float  # distance from the top of the text box


def _load_face(font_path: Path, size: int, weight: int) -> _Face:
    font = ImageFont.truetype(str(font_path), size)
    try:
        axes = font.get_variation_axes()
    except OSError:
        return _Face(font, str(font_path), size, ())  # a static (e.g. brand-uploaded) font - use as-is
    values: list[float] = []
    variations: list[tuple[str, float]] = []
    for axis in axes:
        tag = _AXIS_TAGS.get(axis["name"])
        if tag == "wght":
            value = weight
        elif tag == "opsz":
            value = size * _OPTICAL_SIZE_PER_PIXEL
        else:
            value = axis["default"]
        value = min(axis["maximum"], max(axis["minimum"], value))
        values.append(value)
        if tag:
            variations.append((tag, value))
    try:
        font.set_variation_by_axes(values)
    except OSError:
        return _Face(font, str(font_path), size, ())
    return _Face(font, str(font_path), size, tuple(variations))


@lru_cache(maxsize=16)
def _hb_font(path: str, variations: tuple[tuple[str, float], ...]):
    hb_font = _hb.Font(_hb.Face(_hb.Blob.from_file_path(path)))
    if variations:
        hb_font.set_variations(dict(variations))
    return hb_font


def _pen_offsets(text: str, face: _Face) -> tuple[list[float], float] | None:
    """Kerned x position of each character from the start of the line, and the
    line's total advance, in pixels. None when HarfBuzz is not installed, or
    when its result does not map one glyph to one character (combining
    accents, right-to-left scripts); the caller then draws the line the old,
    unkerned way instead of failing."""
    if _hb is None or not text:
        return None
    hb_font = _hb_font(face.path, face.variations)
    buf = _hb.Buffer()
    buf.add_codepoints([ord(ch) for ch in text])
    buf.guess_segment_properties()
    _hb.shape(hb_font, buf, _NO_LIGATURES)
    infos = buf.glyph_infos
    if len(infos) != len(text) or any(info.cluster != i for i, info in enumerate(infos)):
        return None
    scale = face.size / hb_font.face.upem
    offsets: list[float] = []
    pen = 0.0
    for pos in buf.glyph_positions:
        offsets.append(pen + pos.x_offset * scale)
        pen += pos.x_advance * scale
    return offsets, pen


def _text_width(text: str, face: _Face) -> float:
    shaped = _pen_offsets(text, face)
    return shaped[1] if shaped is not None else face.font.getlength(text)


def _cap_height(face: _Face) -> int:
    return -face.font.getbbox("H", anchor="ls")[1]


def _ink_left(face: _Face, char: str) -> int:
    """Pixels from the pen position to the first inked column of `char`
    (Pillow's getbbox reports the pen position, not the ink, on the left)."""
    left = face.font.getbbox(char, anchor="ls")[0]
    ink = face.font.getmask(char, anchor="ls").getbbox()
    return left + (ink[0] if ink else 0)


def _descent(face: _Face) -> int:
    return face.font.getbbox("gjpqy", anchor="ls")[3]


def _wrap_words(text: str, face: _Face, max_width: float) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if _text_width(candidate, face) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _balanced_wrap(text: str, face: _Face, max_width: float) -> list[str]:
    """Same number of lines as a plain wrap, but with the words spread evenly
    across them (like CSS `text-wrap: balance`), so a headline never ends on
    one stranded word: finds the narrowest width that still needs no more
    lines than the plain wrap at `max_width`."""
    lines = _wrap_words(text, face, max_width)
    if len(lines) < 2:
        return lines
    low = max(_text_width(word, face) for word in text.split())
    high = float(max_width)
    if low >= high:
        return lines
    for _ in range(14):
        mid = (low + high) / 2
        if len(_wrap_words(text, face, mid)) <= len(lines):
            high = mid
        else:
            low = mid
    return _wrap_words(text, face, high)


def _stack_lines(headline: _Face, headline_lines: list[str], support: _Face, support_lines: list[str]) -> list[_PlacedLine]:
    placed: list[_PlacedLine] = []
    baseline = float(_cap_height(headline))  # capitals start exactly at the box top
    for line in headline_lines:
        placed.append(_PlacedLine(line, headline, baseline))
        baseline += headline.size * _HEADLINE_LEADING
    if support_lines:
        if placed:
            baseline = placed[-1].baseline + _descent(headline) + support.size * _HEADLINE_TO_SUPPORT_GAP + _cap_height(support)
        else:
            baseline = float(_cap_height(support))
        for line in support_lines:
            placed.append(_PlacedLine(line, support, baseline))
            baseline += support.size * _SUPPORT_LEADING
    return placed


def _split_text(text: str) -> tuple[str, list[str]] | None:
    """(headline, supporting paragraphs) - the first non-empty line is the headline."""
    lines_raw = [line.strip() for line in text.split("\n") if line.strip()]
    if not lines_raw:
        return None
    return lines_raw[0], lines_raw[1:]


def _lines_at_size(
    parts: tuple[str, list[str]], box_w: int, size: int, font_path: Path, *, balance: bool = True
) -> list[_PlacedLine]:
    headline_text, supporting = parts
    headline = _load_face(font_path, size, _HEADLINE_WEIGHT)
    support = _load_face(font_path, max(12, int(size * _SUPPORT_SCALE)), _SUPPORT_WEIGHT)
    wrap = _balanced_wrap if balance else _wrap_words
    headline_lines = wrap(headline_text, headline, box_w)
    support_lines = [line for paragraph in supporting for line in wrap(paragraph, support, box_w)]
    return _stack_lines(headline, headline_lines, support, support_lines)


def _block_height(placed: list[_PlacedLine]) -> float:
    return placed[-1].baseline + _descent(placed[-1].face)


def _block_width(placed: list[_PlacedLine]) -> float:
    return max(_text_width(line.text, line.face) for line in placed)


def _fitted_size(text: str, box_w: int, box_h: int, font_path: Path) -> int | None:
    """The largest headline size (even px, 96 down to 12) whose text fits the box.
    Not capped at the box height: one line of capitals and descenders is
    shorter than its font size, so a tight box still fits its own size."""
    parts = _split_text(text)
    if parts is None:
        return None
    size = 96
    while size > 12:
        placed = _lines_at_size(parts, box_w, size, font_path, balance=False)
        if _block_height(placed) <= box_h and _block_width(placed) <= box_w:
            break
        size -= 2
    return size


def _plan_text(text: str, box_w: int, box_h: int, font_path: Path) -> list[_PlacedLine]:
    """Lines to draw and where (relative to the box), at the largest size that
    fits the box: first line bold (the headline), any further lines a smaller
    supporting line. Pure measurement - nothing is drawn here."""
    size = _fitted_size(text, box_w, box_h, font_path)
    if size is None:
        return []
    # Balancing keeps the line count, so the height that fitted still fits.
    return _lines_at_size(_split_text(text), box_w, size, font_path)


def _draw_line(draw: ImageDraw.ImageDraw, x: float, baseline: float, text: str, face: _Face, fill) -> None:
    """Draws one line with its baseline at `baseline` and the first letter's
    visible left edge exactly at `x`: the letter's own built-in side space is
    taken off, the way a designer lines text up with a logo edge."""
    if not text:
        return
    _draw_at_pen(draw, x - _ink_left(face, text[0]), baseline, text, face, fill)


def _draw_at_pen(draw: ImageDraw.ImageDraw, pen_x: float, baseline: float, text: str, face: _Face, fill) -> None:
    """Draws `text` kerned, starting at pen position `pen_x` (no side-space adjustment): for words that continue a
    line (visual_agent/styled_text.py)."""
    shaped = _pen_offsets(text, face)
    if shaped is None:
        draw.text((pen_x, baseline), text, font=face.font, fill=fill, anchor="ls")
        return
    for char, offset in zip(text, shaped[0]):
        if not char.isspace():
            draw.text((pen_x + offset, baseline), char, font=face.font, fill=fill, anchor="ls")


def render_text_layer(image: Image.Image, layer: dict, font_path: Path | None = None) -> None:
    """Draws `layer['text']` into `image` in place, word-wrapped and shrunk
    to fit the layer's box (shrink-to-fit, not a separate font-size control
    - resizing the box is how the user controls text size). First line is
    bold (the headline), any further lines are a smaller supporting line -
    the same "bold headline + smaller supporting line" look the Image
    Prompt brief used to ask gpt-image-2 to paint itself. Letters are kerned,
    the text's visible left edge sits on the box's left edge and the
    capitals' tops on its top edge (see _plan_text / _draw_line).
    """
    text = (layer.get("text") or "").strip()
    if not text:
        return

    box_x = int(layer["x"] * image.width)
    box_y = int(layer["y"] * image.height)
    box_w = max(1, int(layer["width"] * image.width))
    box_h = max(1, int(layer["height"] * image.height))

    draw = ImageDraw.Draw(image)
    for line in _plan_text(text, box_w, box_h, font_path or DEFAULT_FONT_PATH):
        _draw_line(draw, box_x, box_y + line.baseline, line.text, line.face, _HEADLINE_COLOR)


# --- Glass panel -------------------------------------------------------------
# A frosted glass card drawn by code behind the logo and headline: the picture
# under it is blurred and washed with white, with a thin light edge and a soft
# shadow. Drawn by code (not asked of the image model) so it always lines up
# with the text and keeps dark text readable on any background.

_GLASS_WHITE_SHARE = 0.62  # how much white is mixed into the blurred picture
_GLASS_BLUR = 0.03  # blur radius, fraction of the image's shorter side
_GLASS_RADIUS = 0.06  # rounded-corner radius, fraction of the shorter side
_GLASS_EDGE_OPACITY = 0.8
_GLASS_EDGE_WIDTH = 0.002
_SHADOW_COLOR = (38, 51, 103)  # brand Indigo #263367
_SHADOW_OPACITY = 0.18
_SHADOW_BLUR = 0.02
_SHADOW_OFFSET = 0.008
_SUPERSAMPLE = 4  # rounded edges are drawn 4x larger and scaled down, for smooth curves
_CORNER_KEYS = ("tl", "tr", "br", "bl")  # Pillow's rounded_rectangle corner order


def _panel_shape(size: tuple[int, int], layer: dict, *, offset_y: float = 0.0, outline_width: int = 0) -> Image.Image:
    """Full-image "L" mask of the panel. A side that touches the image edge is
    pushed past it, so the panel bleeds off that edge: no rounded corner or
    light edge shows there, only on the sides facing into the picture."""
    width, height = size
    ss = _SUPERSAMPLE
    radius = layer.get("radius")
    radius = max(0.0, float(_GLASS_RADIUS if radius is None else radius)) * min(width, height)
    x0, y0 = layer["x"] * width, layer["y"] * height + offset_y
    x1, y1 = (layer["x"] + layer["width"]) * width, (layer["y"] + layer["height"]) * height + offset_y
    bleed = 2 * radius + outline_width
    if layer["x"] <= 0.002:
        x0 = -bleed
    if layer["y"] <= 0.002:
        y0 = -bleed
    if layer["x"] + layer["width"] >= 0.998:
        x1 = width + bleed
    if layer["y"] + layer["height"] >= 0.998:
        y1 = height + bleed
    corners = layer.get("corners") or PANEL_DEFAULT_CORNERS
    mask = Image.new("L", (width * ss, height * ss), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [x0 * ss, y0 * ss, x1 * ss, y1 * ss],
        radius=radius * ss,
        fill=None if outline_width else 255,
        outline=255 if outline_width else None,
        width=outline_width * ss if outline_width else 0,
        corners=tuple(key in corners for key in _CORNER_KEYS),
    )
    return mask.resize(size, Image.LANCZOS)


def _render_glass_panel(image: Image.Image, layer: dict) -> None:
    width, height = image.size
    short_side = min(width, height)
    if layer["width"] <= 0 or layer["height"] <= 0:
        return

    if layer.get("shadow") is not False:  # False: the text panel beside a post's picture casts none onto it
        shadow_mask = _panel_shape(image.size, layer, offset_y=_SHADOW_OFFSET * short_side)
        shadow_mask = shadow_mask.filter(ImageFilter.GaussianBlur(_SHADOW_BLUR * short_side))
        shadow = Image.new("RGBA", image.size, (*_SHADOW_COLOR, 0))
        shadow.putalpha(shadow_mask.point(lambda p: int(p * _SHADOW_OPACITY)))
        image.alpha_composite(shadow)

    body = _panel_shape(image.size, layer)
    blurred = image.convert("RGB").filter(ImageFilter.GaussianBlur(_GLASS_BLUR * short_side))
    frosted = Image.blend(blurred, Image.new("RGB", image.size, (255, 255, 255)), _GLASS_WHITE_SHARE)
    image.paste(frosted.convert("RGBA"), (0, 0), body)

    edge = _panel_shape(image.size, layer, outline_width=max(1, round(_GLASS_EDGE_WIDTH * short_side)))
    light = Image.new("RGBA", image.size, (255, 255, 255, 0))
    light.putalpha(edge.point(lambda p: int(p * _GLASS_EDGE_OPACITY)))
    image.alpha_composite(light)


def _trim_transparent_edges(img: Image.Image) -> Image.Image:
    """Crops fully transparent margins off an RGBA image, so the logo's visible
    edge - not its file's empty padding - lands at the layer's x/y. Only
    empty pixels are removed; the logo itself is not changed."""
    bbox = img.split()[-1].getbbox()
    if bbox is None or bbox == (0, 0, img.width, img.height):
        return img
    return img.crop(bbox)


def render_layers(background_png_bytes: bytes, layers: list[dict], resolve_asset_path, font_path: Path | None = None) -> bytes:
    """Deterministically composites `layers` (array order = z-order, index 0
    at the back) onto `background_png_bytes`. `resolve_asset_path` resolves
    a layer's `asset_link` the same way `app.storage.resolve_asset_path`
    does - kept as a parameter rather than an import so this module stays
    storage-agnostic, same reasoning as composite_logo taking a `Path`.
    """
    image = Image.open(io.BytesIO(background_png_bytes)).convert("RGBA")

    for layer in layers:
        layer_type = layer.get("type")
        if layer_type == "text" and layer.get("style"):
            from .styled_text import render_styled_text  # styled_text.py builds on this module

            render_styled_text(image, layer, font_path)
        elif layer_type == "text":
            render_text_layer(image, layer, font_path)
        elif layer_type == "panel":
            _render_glass_panel(image, layer)
        elif layer_type == "shape":
            from .styled_text import render_shape

            render_shape(image, layer)
        elif layer_type == "icon":
            from .icons import render_icon

            render_icon(image, layer)
        elif layer_type in ("logo", "asset"):
            asset_link = layer.get("asset_link")
            if not asset_link:
                continue
            try:
                asset_img = _trim_transparent_edges(Image.open(resolve_asset_path(asset_link)).convert("RGBA"))
            except (FileNotFoundError, OSError):
                continue
            box_w = max(1, int(layer["width"] * image.width))
            box_h = max(1, int(layer["height"] * image.height))
            # Never upscale past the asset's real size - only shrink to fit,
            # same guarantee as composite_logo.
            scale = min(1.0, box_w / asset_img.width, box_h / asset_img.height)
            new_size = (max(1, int(asset_img.width * scale)), max(1, int(asset_img.height * scale)))
            asset_resized = asset_img.resize(new_size, Image.LANCZOS)
            x = int(layer["x"] * image.width)
            y = int(layer["y"] * image.height)
            image.paste(asset_resized, (x, y), asset_resized)

    out = io.BytesIO()
    image.convert("RGB").save(out, format="PNG")
    return out.getvalue()
