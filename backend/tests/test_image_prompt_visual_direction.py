"""Unit tests for visual_agent.image_prompt_client.visual_direction_prompt_bits
and its wiring into SYSTEM_PROMPT - pure string logic, no API call."""
from __future__ import annotations

from visual_agent.image_prompt_client import SYSTEM_PROMPT, visual_direction_prompt_bits

_BASE_FORMAT_ARGS = dict(
    persona="You are an expert LinkedIn visual content creator.",
    industry="IT",
    topic_name="Example Topic",
    caption="Example caption.",
    short_brief="Example brief.",
    hashtags_str="#Example",
    image_text="Example Headline",
    brand_name="DynaTech Systems",
    available_assets_str="(none on file)",
)


def test_no_visual_direction_falls_back_to_legacy_prompt_text():
    bits = visual_direction_prompt_bits(None, "IT")
    assert bits["visual_direction_block"] == ""
    assert "additional callout" in bits["eye_catcher_rule"]
    assert "concrete, specific illustrative scene" in bits["primary_visual_rule"]
    assert bits["avoid_rule"] == ""
    # The whole prompt must still format cleanly with the legacy fallback bits.
    SYSTEM_PROMPT.format(**_BASE_FORMAT_ARGS, **bits)


def test_eye_catcher_needed_is_passed_through_verbatim():
    vd = {"eye_catcher_needed": True, "eye_catcher_text": "LIVE WEBINAR", "primary_visual": "", "avoid": []}
    bits = visual_direction_prompt_bits(vd, "IT")
    assert "LIVE WEBINAR" in bits["eye_catcher_rule"]
    assert "do not add one" not in bits["eye_catcher_rule"]
    SYSTEM_PROMPT.format(**_BASE_FORMAT_ARGS, **bits)


def test_eye_catcher_not_needed_tells_model_to_skip_it():
    vd = {"eye_catcher_needed": False, "eye_catcher_text": "", "primary_visual": "", "avoid": []}
    bits = visual_direction_prompt_bits(vd, "IT")
    assert "does not need one" in bits["eye_catcher_rule"]
    SYSTEM_PROMPT.format(**_BASE_FORMAT_ARGS, **bits)


def test_primary_visual_overrides_the_generic_scene_instruction():
    vd = {"eye_catcher_needed": False, "eye_catcher_text": "", "primary_visual": "A specific dashboard screen.", "avoid": []}
    bits = visual_direction_prompt_bits(vd, "IT")
    assert "A specific dashboard screen." in bits["primary_visual_rule"]
    assert "concrete, specific illustrative scene" not in bits["primary_visual_rule"]
    SYSTEM_PROMPT.format(**_BASE_FORMAT_ARGS, **bits)


def test_avoid_list_becomes_an_explicit_rule():
    vd = {"eye_catcher_needed": False, "eye_catcher_text": "", "primary_visual": "", "avoid": ["a competitor logo", "real customer data"]}
    bits = visual_direction_prompt_bits(vd, "IT")
    assert "a competitor logo" in bits["avoid_rule"]
    assert "real customer data" in bits["avoid_rule"]
    SYSTEM_PROMPT.format(**_BASE_FORMAT_ARGS, **bits)


def test_empty_dict_behaves_like_no_visual_direction():
    assert visual_direction_prompt_bits({}, "IT") == visual_direction_prompt_bits(None, "IT")
