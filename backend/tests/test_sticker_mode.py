"""Unit tests for Phase 3's sticker-mode fixes: real-transparency validation
+ retry + background-removal fallback on generate_sticker, and trimming a
sticker's own transparent margins before pasting it into the selection."""
from __future__ import annotations

import base64
import io
from types import SimpleNamespace
from unittest.mock import MagicMock

from PIL import Image

from visual_agent.compositor import has_real_transparency, paste_sticker_bytes, remove_background_naive
from visual_agent.config import VisualConfig
from visual_agent.visual_client import VisualAgent, VisualAgentError


def _png_bytes(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _opaque_square(size=(64, 64), color=(10, 10, 10)) -> bytes:
    """What a broken generate_sticker call can come back as: no real
    transparency at all despite background="transparent" being requested."""
    return _png_bytes(Image.new("RGBA", size, (*color, 255)))


def _real_transparent_sticker(size=(64, 64)) -> bytes:
    """A genuine sticker: an opaque subject in the middle, transparent
    everywhere else (including every corner)."""
    img = Image.new("RGBA", size, (255, 255, 255, 0))
    cx0, cy0, cx1, cy1 = size[0] // 4, size[1] // 4, 3 * size[0] // 4, 3 * size[1] // 4
    for y in range(cy0, cy1):
        for x in range(cx0, cx1):
            img.putpixel((x, y), (200, 30, 30, 255))
    return _png_bytes(img)


def _small_subject_on_big_transparent_canvas(canvas_size=(200, 200), subject_box=(80, 80, 120, 120)) -> bytes:
    img = Image.new("RGBA", canvas_size, (0, 0, 0, 0))
    x0, y0, x1, y1 = subject_box
    for y in range(y0, y1):
        for x in range(x0, x1):
            img.putpixel((x, y), (0, 150, 0, 255))
    return _png_bytes(img)


def _selection_mask(size, box):
    mask = Image.new("RGBA", size, (255, 255, 255, 0))
    x0, y0, x1, y1 = box
    for y in range(y0, y1):
        for x in range(x0, x1):
            mask.putpixel((x, y), (255, 255, 255, 255))
    return _png_bytes(mask)


# --- has_real_transparency -------------------------------------------------


def test_has_real_transparency_false_for_opaque_square():
    assert has_real_transparency(_opaque_square()) is False


def test_has_real_transparency_false_for_rgb_with_no_alpha():
    assert has_real_transparency(_png_bytes(Image.new("RGB", (64, 64), (1, 2, 3)))) is False


def test_has_real_transparency_true_for_real_sticker():
    assert has_real_transparency(_real_transparent_sticker()) is True


# --- remove_background_naive ------------------------------------------------


def test_remove_background_naive_clears_corner_connected_region():
    size = (100, 100)
    img = Image.new("RGBA", size, (240, 240, 240, 255))  # light gray "background"
    for y in range(40, 60):
        for x in range(40, 60):
            img.putpixel((x, y), (10, 10, 200, 255))  # unrelated subject color, in the middle
    png = _png_bytes(img)

    fallback = remove_background_naive(png)
    out = Image.open(io.BytesIO(fallback)).convert("RGBA")

    assert out.getpixel((0, 0))[3] == 0  # corner is now transparent
    assert out.getpixel((50, 50))[3] == 255  # subject untouched
    assert has_real_transparency(fallback) is True


# --- paste_sticker_bytes: trims the sticker's own transparent margins ------


def test_paste_sticker_bytes_trims_margins_before_fitting():
    original = _png_bytes(Image.new("RGB", (200, 200), (5, 5, 5)))
    sticker = _small_subject_on_big_transparent_canvas()
    mask = _selection_mask((200, 200), (0, 0, 50, 50))  # small selection box

    result = paste_sticker_bytes(original, sticker, mask)
    out = Image.open(io.BytesIO(result)).convert("RGB")

    # The 40x40 subject must fill (most of) the 50x50 selection box, not be
    # scaled down as if it were still on its original 200x200 canvas.
    assert out.getpixel((25, 25)) == (0, 150, 0)


# --- VisualAgent.generate_sticker: retry + fallback, mocked images.generate -


def _fake_config() -> VisualConfig:
    return VisualConfig(
        endpoint="https://example.test/openai/v1",
        api_key="fake-key",
        image_deployment="gpt-image-2",
        image_size="1024x1024",
        fill_n_default=2,
        fill_n_max=3,
        fill_input_fidelity=False,
    )


def _fake_generate_result(png: bytes):
    return SimpleNamespace(data=[SimpleNamespace(b64_json=base64.b64encode(png).decode())])


def test_generate_sticker_returns_first_result_when_already_transparent():
    agent = VisualAgent(_fake_config())
    good = _real_transparent_sticker()
    agent._client.images.generate = MagicMock(return_value=_fake_generate_result(good))

    result = agent.generate_sticker("a cat")
    assert result == good
    assert agent._client.images.generate.call_count == 1


def test_generate_sticker_retries_once_then_uses_the_good_retry():
    agent = VisualAgent(_fake_config())
    bad = _opaque_square()
    good = _real_transparent_sticker()
    agent._client.images.generate = MagicMock(
        side_effect=[_fake_generate_result(bad), _fake_generate_result(good)]
    )

    result = agent.generate_sticker("a cat")
    assert result == good
    assert agent._client.images.generate.call_count == 2


def test_generate_sticker_falls_back_to_background_removal_after_failed_retry():
    agent = VisualAgent(_fake_config())
    size = (100, 100)
    img = Image.new("RGBA", size, (240, 240, 240, 255))
    for y in range(40, 60):
        for x in range(40, 60):
            img.putpixel((x, y), (10, 10, 200, 255))
    opaque_with_removable_background = _png_bytes(img)

    agent._client.images.generate = MagicMock(
        return_value=_fake_generate_result(opaque_with_removable_background)
    )

    result = agent.generate_sticker("a cat")
    assert agent._client.images.generate.call_count == 2  # original attempt + one retry
    assert has_real_transparency(result) is True


def test_generate_sticker_raises_if_fallback_also_fails():
    agent = VisualAgent(_fake_config())
    bad = _opaque_square()  # uniform color everywhere - flood fill removes the whole image, still no corner variation
    agent._client.images.generate = MagicMock(return_value=_fake_generate_result(bad))

    try:
        agent.generate_sticker("a cat")
        assert False, "expected VisualAgentError when neither the retry nor the fallback produce real transparency"
    except VisualAgentError as exc:
        assert "transparen" in str(exc).lower()
