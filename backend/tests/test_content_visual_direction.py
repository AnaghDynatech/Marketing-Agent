"""Unit tests for content_agent.llm_client.check_visual_direction - pure,
no API calls, no DB (same testing approach as test_content_validation.py)."""
from __future__ import annotations

from content_agent.llm_client import (
    AVOID_ITEM_MAX_WORDS,
    AVOID_MAX_ITEMS,
    EYE_CATCHER_MAX_WORDS,
    PRIMARY_VISUAL_MAX_WORDS,
    check_visual_direction,
)


def _valid() -> dict:
    return {
        "eye_catcher_needed": True,
        "eye_catcher_text": "LIVE WEBINAR",
        "primary_visual": "A clean product screenshot showing the configurator described in the source.",
        "avoid": ["a competitor logo"],
    }


def test_valid_block_has_no_problems():
    assert check_visual_direction(_valid()) == []


def test_missing_block_is_a_problem():
    assert check_visual_direction(None) != []
    assert check_visual_direction("not a dict") != []


def test_eye_catcher_needed_but_text_empty():
    vd = _valid()
    vd["eye_catcher_text"] = ""
    problems = check_visual_direction(vd)
    assert any("eye_catcher_text is empty" in p for p in problems)


def test_eye_catcher_text_set_but_not_needed():
    vd = _valid()
    vd["eye_catcher_needed"] = False
    problems = check_visual_direction(vd)
    assert any("eye_catcher_needed is false" in p for p in problems)


def test_eye_catcher_text_too_long():
    vd = _valid()
    vd["eye_catcher_text"] = " ".join(["word"] * (EYE_CATCHER_MAX_WORDS + 1))
    problems = check_visual_direction(vd)
    assert any("eye_catcher_text has" in p for p in problems)


def test_primary_visual_empty_is_a_problem():
    vd = _valid()
    vd["primary_visual"] = ""
    problems = check_visual_direction(vd)
    assert any("primary_visual is empty" in p for p in problems)


def test_primary_visual_too_long():
    vd = _valid()
    vd["primary_visual"] = " ".join(["word"] * (PRIMARY_VISUAL_MAX_WORDS + 1))
    problems = check_visual_direction(vd)
    assert any("primary_visual has" in p for p in problems)


def test_avoid_too_many_items():
    vd = _valid()
    vd["avoid"] = [f"item {i}" for i in range(AVOID_MAX_ITEMS + 1)]
    problems = check_visual_direction(vd)
    assert any("avoid has" in p for p in problems)


def test_avoid_item_too_long():
    vd = _valid()
    vd["avoid"] = [" ".join(["word"] * (AVOID_ITEM_MAX_WORDS + 1))]
    problems = check_visual_direction(vd)
    assert any("avoid item is over" in p for p in problems)


def test_no_eye_catcher_is_valid():
    vd = _valid()
    vd["eye_catcher_needed"] = False
    vd["eye_catcher_text"] = ""
    assert check_visual_direction(vd) == []
