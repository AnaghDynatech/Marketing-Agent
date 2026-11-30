"""Places a brand asset (e.g. the company logo) onto a generated image with
plain image compositing - no AI model ever sees or touches the asset's
pixels, so it can't redraw, reinterpret or hallucinate a version of it. The
only operations applied are a straightforward, non-destructive resize
(Lanczos resampling, never upscaled) and a paste at a fixed position - the
same thing any design tool does when you place a logo on a canvas.
"""
from __future__ import annotations

import io
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageStat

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
_HEADLINE_COLOR = (26, 26, 46, 255)  # near-black navy - legible on the light reserved band
# the Image Prompt brief now always asks for (see image_prompt_client.py)


def default_layers_for(
    image_text: str,
    brand_file_link: str | None,
    other_asset_links: list[str] | None = None,
) -> list[dict]:
    """One sensible starting layout, reused across all LAYOUTS values for now
    (not per-layout-tuned - an explicit scope cut): a top-band text layer,
    the logo at its familiar top-left corner, and any other relevant brand
    assets at the familiar bottom-right corner - the same positions
    composite_logo/composite_asset used before, just now expressed as real,
    independently movable/resizable/deletable layers (fractions of the
    image, 0-1) instead of baked-in fixed corners.
    """
    layers: list[dict] = [
        {
            "id": str(uuid.uuid4()),
            "type": "text",
            "x": 0.05,
            "y": 0.13,
            "width": 0.9,
            "height": 0.19,
            "text": image_text or "",
        },
    ]
    if brand_file_link:
        layers.append(
            {
                "id": str(uuid.uuid4()),
                "type": "logo",
                "x": 0.03,
                "y": 0.03,
                "width": 0.28,
                "height": 0.09,
                "asset_link": brand_file_link,
            }
        )
    for link in other_asset_links or []:
        layers.append(
            {
                "id": str(uuid.uuid4()),
                "type": "asset",
                "x": 0.72,
                "y": 0.84,
                "width": 0.14,
                "height": 0.1,
                "asset_link": link,
            }
        )
    return layers


def _load_font(font_path: Path, size: int, weight: int) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(font_path), size)
    try:
        axes = font.get_variation_axes()
    except OSError:
        return font  # a non-variable (e.g. brand-uploaded static) font - use as-is
    values = [axis["default"] for axis in axes]
    names = [axis["name"] for axis in axes]
    if b"Weight" in names:
        values[names.index(b"Weight")] = weight
    try:
        font.set_variation_by_axes(values)
    except OSError:
        pass
    return font


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    if not text:
        return []
    lines: list[str] = []
    for paragraph in text.split("\n"):
        words = paragraph.split()
        if not words:
            continue
        current = words[0]
        for word in words[1:]:
            candidate = f"{current} {word}"
            if draw.textlength(candidate, font=font) <= max_width:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def _line_height(font: ImageFont.FreeTypeFont) -> int:
    bbox = font.getbbox("Agjy")
    return int((bbox[3] - bbox[1]) * 1.35)


def render_text_layer(image: Image.Image, layer: dict, font_path: Path | None = None) -> None:
    """Draws `layer['text']` into `image` in place, word-wrapped and shrunk
    to fit the layer's box (shrink-to-fit, not a separate font-size control
    - resizing the box is how the user controls text size). First line is
    bold (the headline), any further lines are a smaller supporting line -
    the same "bold headline + smaller supporting line" look the Image
    Prompt brief used to ask gpt-image-2 to paint itself.
    """
    text = (layer.get("text") or "").strip()
    if not text:
        return

    active_font_path = font_path or DEFAULT_FONT_PATH
    box_x = int(layer["x"] * image.width)
    box_y = int(layer["y"] * image.height)
    box_w = max(1, int(layer["width"] * image.width))
    box_h = max(1, int(layer["height"] * image.height))

    lines_raw = [l for l in text.split("\n") if l.strip()]
    headline = lines_raw[0] if lines_raw else ""
    supporting = "\n".join(lines_raw[1:])

    draw = ImageDraw.Draw(image)
    headline_font = support_font = headline_lines = support_lines = None
    for size in range(min(96, box_h), 11, -2):
        headline_font = _load_font(active_font_path, size, weight=700)
        support_font = _load_font(active_font_path, max(12, int(size * 0.55)), weight=400)
        headline_lines = _wrap_text(draw, headline, headline_font, box_w)
        support_lines = _wrap_text(draw, supporting, support_font, box_w) if supporting else []
        total_h = _line_height(headline_font) * len(headline_lines) + _line_height(support_font) * len(
            support_lines
        )
        if total_h <= box_h or size <= 12:
            break

    y = box_y
    for line in headline_lines or []:
        draw.text((box_x, y), line, font=headline_font, fill=_HEADLINE_COLOR)
        y += _line_height(headline_font)
    if support_lines:
        for line in support_lines:
            draw.text((box_x, y), line, font=support_font, fill=_HEADLINE_COLOR)
            y += _line_height(support_font)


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
        if layer_type == "text":
            render_text_layer(image, layer, font_path)
        elif layer_type in ("logo", "asset"):
            asset_link = layer.get("asset_link")
            if not asset_link:
                continue
            try:
                asset_img = Image.open(resolve_asset_path(asset_link)).convert("RGBA")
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
