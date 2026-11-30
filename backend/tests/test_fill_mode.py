"""Unit tests for the canvas "fill mode" (real images.edit call that sees
the original image, as opposed to sticker mode's standalone generation).
Pure Pillow/string logic plus one mocked images.edit call - no real API
calls, no network."""
from __future__ import annotations

import base64
import io
from types import SimpleNamespace
from unittest.mock import MagicMock

from PIL import Image

from visual_agent.compositor import (
    composite_fill,
    crop_back,
    image_size,
    invert_selection_mask,
    is_blank_image,
    letterbox_to_size,
    nearest_supported_size,
)
from visual_agent.config import VisualConfig
from visual_agent.visual_client import SUPPORTED_FILL_SIZES, VisualAgent, VisualAgentError, build_fill_prompt


def _solid_png(size, color, mode="RGB"):
    img = Image.new(mode, size, color)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _selection_mask(size, box):
    """opaque = selected, matching this app's own convention everywhere."""
    mask = Image.new("RGBA", size, (255, 255, 255, 0))
    x0, y0, x1, y1 = box
    for y in range(y0, y1):
        for x in range(x0, x1):
            mask.putpixel((x, y), (255, 255, 255, 255))
    out = io.BytesIO()
    mask.save(out, format="PNG")
    return out.getvalue()


# --- build_fill_prompt -------------------------------------------------


def test_build_fill_prompt_wraps_a_real_request():
    wrapped = build_fill_prompt("a cat")
    assert "a cat" in wrapped
    assert "masked area" in wrapped.lower()
    assert "keep everything outside" in wrapped.lower()


def test_build_fill_prompt_empty_means_remove():
    wrapped = build_fill_prompt("   ")
    assert "remove" in wrapped.lower()
    assert "fill it naturally" in wrapped.lower()


# --- invert_selection_mask ----------------------------------------------


def test_invert_selection_mask_flips_polarity():
    size = (100, 100)
    selection = _selection_mask(size, (20, 20, 60, 60))  # opaque = selected

    inverted = invert_selection_mask(selection)
    img = Image.open(io.BytesIO(inverted)).convert("RGBA")

    # Previously-selected (opaque) pixel is now transparent (the "edit here"
    # polarity images.edit expects).
    assert img.getpixel((40, 40))[3] == 0
    # Previously-unselected (transparent) pixel is now opaque (unchanged).
    assert img.getpixel((5, 5))[3] == 255


# --- composite_fill -------------------------------------------------------


def test_composite_fill_identical_outside_feather_band():
    size = (500, 500)
    original_color = (10, 20, 200)  # distinct blue
    generated_color = (220, 15, 10)  # distinct red
    original = _solid_png(size, original_color)
    generated = _solid_png(size, generated_color)
    selection = _selection_mask(size, (200, 200, 300, 300))

    result = composite_fill(original, generated, selection, dilate_px=3, blur_px=3)
    out = Image.open(io.BytesIO(result)).convert("RGB")

    # Well inside the selection: should be (at least mostly) the generated color.
    assert out.getpixel((250, 250)) == generated_color

    # Far outside the selection (and well outside any dilate+blur band):
    # must be byte-identical to the original everywhere.
    for point in [(0, 0), (499, 0), (0, 499), (499, 499), (10, 250), (250, 10), (490, 250)]:
        assert out.getpixel(point) == original_color, f"pixel {point} drifted from the original"


def test_composite_fill_selection_touching_border_does_not_crash():
    size = (200, 200)
    original = _solid_png(size, (0, 0, 0))
    generated = _solid_png(size, (255, 255, 255))
    selection = _selection_mask(size, (0, 0, 40, 40))  # touches the top-left corner

    result = composite_fill(original, generated, selection)
    out = Image.open(io.BytesIO(result)).convert("RGB")
    assert out.size == size
    # Opposite corner, far from the border selection, must be untouched.
    assert out.getpixel((199, 199)) == (0, 0, 0)


# --- nearest_supported_size / letterbox_to_size / crop_back -------------


def test_nearest_supported_size_matches_aspect_ratio():
    assert nearest_supported_size(1024, 1024, SUPPORTED_FILL_SIZES) == (1024, 1024)
    assert nearest_supported_size(800, 1200, SUPPORTED_FILL_SIZES) == (1024, 1536)
    assert nearest_supported_size(1200, 800, SUPPORTED_FILL_SIZES) == (1536, 1024)


def test_letterbox_round_trip_restores_original_size_and_pixels():
    original_size = (800, 800)
    color = (30, 150, 60)
    image = _solid_png(original_size, color)
    mask = _selection_mask(original_size, (100, 100, 200, 200))
    target_size = nearest_supported_size(*original_size, SUPPORTED_FILL_SIZES)
    assert target_size != original_size  # exercising the padding path

    padded_image, padded_mask, crop_box = letterbox_to_size(image, mask, target_size)
    assert image_size(padded_image) == target_size
    assert image_size(padded_mask) == target_size

    restored = crop_back(padded_image, crop_box)
    assert image_size(restored) == original_size
    restored_img = Image.open(io.BytesIO(restored)).convert("RGB")
    assert restored_img.getpixel((400, 400)) == color


# --- is_blank_image --------------------------------------------------------


def test_is_blank_image_detects_solid_color():
    assert is_blank_image(_solid_png((50, 50), (0, 0, 0))) is True


def test_is_blank_image_false_for_real_content():
    img = Image.new("RGB", (50, 50), (0, 0, 0))
    for x in range(10, 40):
        img.putpixel((x, 25), (255, 255, 255))
    out = io.BytesIO()
    img.save(out, format="PNG")
    assert is_blank_image(out.getvalue()) is False


# --- VisualAgent.fill_region: mocked images.edit, no network -------------


def _fake_visual_config(**overrides) -> VisualConfig:
    defaults = dict(
        endpoint="https://example.test/openai/v1",
        api_key="fake-key",
        image_deployment="gpt-image-2",
        image_size="1024x1024",
        fill_n_default=2,
        fill_n_max=3,
        fill_input_fidelity=False,
    )
    defaults.update(overrides)
    return VisualConfig(**defaults)


def _fake_edit_result(pngs: list[bytes]):
    return SimpleNamespace(data=[SimpleNamespace(b64_json=base64.b64encode(p).decode()) for p in pngs])


def _inverted_edit_mask(size, edit_box):
    """Already in images.edit's own polarity (transparent = edit area) -
    fill_region's real contract, unlike this app's own selection-mask
    convention (see invert_selection_mask)."""
    mask = Image.new("RGBA", size, (255, 255, 255, 255))
    x0, y0, x1, y1 = edit_box
    for y in range(y0, y1):
        for x in range(x0, x1):
            mask.putpixel((x, y), (255, 255, 255, 0))
    out = io.BytesIO()
    mask.save(out, format="PNG")
    return out.getvalue()


def _varied_png_in_box(size, box):
    """A fake model result with real pixel variation INSIDE `box` (the edit
    region), so it reads as genuine content there, not blank."""
    img = Image.new("RGB", size, (0, 0, 0))
    x0, y0, x1, y1 = box
    for i, x in enumerate(range(x0, x1)):
        img.putpixel((x, y0), ((i * 7) % 256, 0, 0))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def test_fill_region_sends_expected_fields_to_images_edit():
    agent = VisualAgent(_fake_visual_config())
    edit_box = (0, 0, 10, 10)
    fake_png = _varied_png_in_box((64, 64), edit_box)

    agent._client.images.edit = MagicMock(return_value=_fake_edit_result([fake_png, fake_png]))

    image_bytes = _solid_png((64, 64), (10, 10, 10))
    inverted_mask_bytes = _inverted_edit_mask((64, 64), edit_box)
    results = agent.fill_region(image_bytes, inverted_mask_bytes, "a cat", n=2, size="1024x1024")

    assert len(results) == 2
    call_kwargs = agent._client.images.edit.call_args.kwargs
    assert call_kwargs["model"] == "gpt-image-2"
    assert call_kwargs["prompt"] == "a cat"
    assert call_kwargs["n"] == 2
    assert call_kwargs["size"] == "1024x1024"
    assert call_kwargs["image"].name == "image.png"
    assert call_kwargs["mask"].name == "mask.png"
    assert "input_fidelity" not in call_kwargs  # flag was off


def test_fill_region_clamps_n_to_configured_max():
    agent = VisualAgent(_fake_visual_config(fill_n_max=3))
    edit_box = (0, 0, 10, 10)
    fake_png = _varied_png_in_box((64, 64), edit_box)
    agent._client.images.edit = MagicMock(return_value=_fake_edit_result([fake_png] * 3))

    image_bytes = _solid_png((64, 64), (10, 10, 10))
    inverted_mask_bytes = _inverted_edit_mask((64, 64), edit_box)
    agent.fill_region(image_bytes, inverted_mask_bytes, "a cat", n=10, size="1024x1024")

    assert agent._client.images.edit.call_args.kwargs["n"] == 3


def test_fill_region_drops_blank_results_and_raises_if_all_blank():
    agent = VisualAgent(_fake_visual_config())
    edit_box = (0, 0, 10, 10)
    blank_png = _solid_png((64, 64), (0, 0, 0))  # no variation anywhere, including inside edit_box
    agent._client.images.edit = MagicMock(return_value=_fake_edit_result([blank_png, blank_png]))

    image_bytes = _solid_png((64, 64), (10, 10, 10))
    inverted_mask_bytes = _inverted_edit_mask((64, 64), edit_box)

    try:
        agent.fill_region(image_bytes, inverted_mask_bytes, "a cat", n=2, size="1024x1024")
        assert False, "expected VisualAgentError for all-blank results"
    except VisualAgentError as exc:
        assert "blank" in str(exc).lower()


def test_fill_region_drops_only_the_edited_region_being_blank():
    """The real bug this guards against: the WHOLE image isn't blank (it's
    a normal picture), but the model filled just the edited region with a
    solid color - is_blank_image alone would miss this; region_is_blank
    must still catch it."""
    agent = VisualAgent(_fake_visual_config())
    edit_box = (20, 20, 40, 40)
    size = (64, 64)
    img = Image.new("RGB", size, (0, 0, 0))
    for x in range(size[0]):
        for y in range(size[1]):
            if not (edit_box[0] <= x < edit_box[2] and edit_box[1] <= y < edit_box[3]):
                img.putpixel((x, y), (x * 3 % 256, y * 3 % 256, 100))
    out = io.BytesIO()
    img.save(out, format="PNG")
    solid_within_edit_region_png = out.getvalue()

    agent._client.images.edit = MagicMock(
        return_value=_fake_edit_result([solid_within_edit_region_png, solid_within_edit_region_png])
    )

    image_bytes = _solid_png(size, (10, 10, 10))
    inverted_mask_bytes = _inverted_edit_mask(size, edit_box)

    try:
        agent.fill_region(image_bytes, inverted_mask_bytes, "a cat", n=2, size="1024x1024")
        assert False, "expected VisualAgentError - edited region was solid-color despite the rest of the image varying"
    except VisualAgentError as exc:
        assert "blank" in str(exc).lower()
