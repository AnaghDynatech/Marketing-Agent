"""Unit tests for visual_agent.compositor - pure Pillow logic, no API calls.

Covers the fix for a real visual defect found by reviewing generated images:
composite_logo used to paste a semi-opaque white "backing plate" behind the
logo regardless of the generated background, which itself looked like a
separate box/patch sitting on top of the image - exactly the "logo sits in
its own differently-colored box" look we don't want. The fix pastes the
logo's own (real, verified) transparency directly onto the background, so
whatever color/gradient is already there shows through everywhere except the
logo's own ink.
"""
from __future__ import annotations

import io

from PIL import Image

from visual_agent.compositor import composite_logo


def _solid_png_bytes(size: tuple[int, int], color: tuple[int, int, int]) -> bytes:
    img = Image.new("RGB", size, color)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _transparent_logo_path(tmp_path, size=(200, 40)):
    logo = Image.new("RGBA", size, (0, 0, 0, 0))
    # A fully opaque dark pixel in the middle - stands in for real logo ink.
    for x in range(size[0] // 2 - 5, size[0] // 2 + 5):
        for y in range(size[1] // 2 - 5, size[1] // 2 + 5):
            logo.putpixel((x, y), (10, 20, 80, 255))
    path = tmp_path / "logo.png"
    logo.save(path)
    return path


def test_composited_corner_shows_the_background_color_not_a_white_plate(tmp_path):
    bg_color = (120, 40, 200)  # a bold saturated purple, nothing like white
    base = _solid_png_bytes((800, 800), bg_color)
    logo_path = _transparent_logo_path(tmp_path)

    result = composite_logo(base, logo_path, position="top-left", padding=10)
    out_img = Image.open(io.BytesIO(result)).convert("RGB")

    # A pixel just outside the logo's own ink, but inside where a backing
    # plate used to be drawn, must now show the original background color -
    # not white/near-white from a manufactured plate.
    corner_pixel = out_img.getpixel((12, 12))
    assert corner_pixel == bg_color, f"expected the bold background to show through, got {corner_pixel}"


def test_logos_own_ink_is_still_pasted_and_unaltered(tmp_path):
    bg_color = (250, 250, 250)
    base = _solid_png_bytes((800, 800), bg_color)
    logo_path = _transparent_logo_path(tmp_path)

    result = composite_logo(base, logo_path, position="top-left", padding=10, max_logo_width=200)
    out_img = Image.open(io.BytesIO(result)).convert("RGB")

    # The logo's dark ink pixel (at its own center, offset by padding) must
    # be pasted exactly as the source file had it - never recolored.
    ink_pixel = out_img.getpixel((10 + 100, 10 + 20))
    assert ink_pixel == (10, 20, 80), f"expected the logo's own ink color untouched, got {ink_pixel}"


def test_positions_still_place_the_logo_near_the_right_edge(tmp_path):
    base = _solid_png_bytes((1000, 1000), (255, 255, 255))
    logo_path = _transparent_logo_path(tmp_path, size=(200, 40))

    result = composite_logo(base, logo_path, position="top-right", padding=20, max_logo_width=200)
    out_img = Image.open(io.BytesIO(result)).convert("RGB")

    # The logo's ink is centered in its own 200x40 box; with no backing
    # plate, it should land flush within [width-20-200, width-20].
    ink_x = 1000 - 20 - 100
    ink_y = 20 + 20
    assert out_img.getpixel((ink_x, ink_y)) == (10, 20, 80)
