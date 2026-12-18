"""Unit tests for visual_agent.image_prompt_client.visual_direction_prompt_bits
and its wiring into SYSTEM_PROMPT - pure string logic, no API call."""
from __future__ import annotations

from visual_agent.image_prompt_client import SYSTEM_PROMPT, picture_rule, visual_direction_prompt_bits

_BASE_FORMAT_ARGS = dict(
    persona="You are an expert LinkedIn visual content creator.",
    industry="IT",
    topic_name="Example Topic",
    caption="Example caption.",
    short_brief="Example brief.",
    hashtags_str="#Example",
    brand_name="DynaTech Systems",
    picture_rule=picture_rule(None),
)


def test_no_visual_direction_falls_back_to_legacy_prompt_text():
    bits = visual_direction_prompt_bits(None, "IT")
    assert bits["visual_direction_block"] == ""
    assert "concrete, specific illustrative scene" in bits["primary_visual_rule"]
    assert bits["avoid_rule"] == ""
    # The whole prompt must still format cleanly with the legacy fallback bits.
    SYSTEM_PROMPT.format(**_BASE_FORMAT_ARGS, **bits)


def test_the_eye_catcher_never_reaches_the_picture_brief():
    # The code draws it as the label on the text panel (visual_agent/post_design.py); the picture has no text.
    vd = {"eye_catcher_needed": True, "eye_catcher_text": "LIVE WEBINAR", "primary_visual": "A webinar stage.",
          "avoid": []}
    prompt = SYSTEM_PROMPT.format(**_BASE_FORMAT_ARGS, **visual_direction_prompt_bits(vd, "IT"))
    assert "LIVE WEBINAR" not in prompt and "eye-catcher" not in prompt
    assert "A webinar stage." in prompt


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


def test_the_picture_rule_asks_for_the_frames_shape_with_nothing_at_its_edges():
    rule = picture_rule((1024, 1536))
    assert "a portrait picture (about 2:3)" in rule
    assert "a little away from all four edges" in rule
    bits = visual_direction_prompt_bits(None, "IT")
    prompt = SYSTEM_PROMPT.format(**{**_BASE_FORMAT_ARGS, "picture_rule": rule}, **bits)
    assert rule in prompt and "the text never covers the picture" in prompt


def test_the_prompt_asks_for_a_full_picture_in_the_brand_style():
    prompt = SYSTEM_PROMPT.format(**_BASE_FORMAT_ARGS, **visual_direction_prompt_bits(None, "IT"))
    assert "edge to edge" in prompt
    assert "one or two rounded corners" in prompt
    assert "no human face" in prompt.lower()
    assert "connector lines" in prompt
    assert "no words, letters" in prompt
