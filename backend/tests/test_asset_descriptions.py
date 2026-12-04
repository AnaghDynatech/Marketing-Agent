"""Unit tests for visual_agent.asset_descriptions - pure logic, no API calls.

The agents only read an asset's name, type and description as text, so two assets that read
alike (or a note that never says when to use the file) make them pick the wrong asset. These
tests pin the rules the upload form shows live and the upload endpoint enforces.
"""
from __future__ import annotations

from visual_agent.asset_descriptions import (
    MAX_DESCRIPTION_LENGTH,
    AssetRef,
    assess,
    similarity,
    trim_to_limit,
)

PARTNER_BADGE = AssetRef(
    1,
    "Microsoft Solutions Partner badge",
    "badge",
    "Only for posts about our Microsoft partnership or certifications.",
)
DT_LOGO = AssetRef(
    2,
    "DynaTech Systems logo",
    "logo",
    "Default company logo. Use on every post unless a co-branded version fits better.",
)
LIBRARY = [PARTNER_BADGE, DT_LOGO]


def _check(a, check_id):
    return next(c for c in a.checks if c.id == check_id)


def test_specific_description_with_a_limit_is_strong():
    a = assess(
        "AI Platform Specialization badge",
        "Only for posts about our AI Platform specialization or Azure AI customer stories.",
        LIBRARY,
        "badge",
    )
    assert a.level == "strong"
    assert a.score >= 80
    assert not a.blocking


def test_restating_the_name_is_vague_and_blocks_the_upload():
    a = assess("DynaTech Systems logo with Microsoft", "logo", [])
    assert a.level == "vague"
    assert a.blocking  # too vague to upload
    assert not _check(a, "when").passed
    assert not _check(a, "length").passed


def test_empty_description_scores_zero():
    a = assess("Headline font", "", [])
    assert a.score == 0
    assert a.level == "vague"


def test_missing_when_and_limit_are_reported_with_a_hint():
    a = assess("Voice agents SDK icon", "Product icon for the voice agents SDK launch.", [])
    assert _check(a, "when").passed
    assert not _check(a, "boundary").passed
    assert "Only for" in _check(a, "boundary").hint


def test_same_description_for_another_asset_is_a_blocking_duplicate():
    a = assess(
        "Partner badge, dark",
        "Only for posts about our Microsoft partnership or certifications.",
        LIBRARY,
        "badge",
    )
    assert a.duplicate_description == {"id": 1, "name": "Microsoft Solutions Partner badge"}
    assert a.level in ("vague", "needs_work")  # a copy never reads as good
    assert any("almost the same" in m for m in a.blocking)
    assert not _check(a, "unique").passed


def test_reworded_duplicate_is_still_caught():
    a = assess(
        "Microsoft partner emblem",
        "Use only on posts about our Microsoft partnership and certifications.",
        LIBRARY,
        "badge",
    )
    assert a.duplicate_description is not None


def test_a_clearly_different_description_is_unique():
    a = assess(
        "Voice agents SDK icon",
        "Product icon for the voice agents SDK. Use on launch announcements, never on partner posts.",
        LIBRARY,
        "icon",
    )
    assert a.duplicate_description is None
    assert _check(a, "unique").passed
    assert not a.blocking


def test_similar_but_not_duplicate_warns_without_blocking():
    a = assess(
        "Microsoft partnership launch visual",
        "Use for posts about our Microsoft partnership announcement, never on certification posts.",
        LIBRARY,
        "background",
    )
    assert a.duplicate_description is None
    assert a.similar and a.similar[0]["id"] == 1
    assert not a.blocking


def test_same_name_in_any_case_or_punctuation_is_a_name_conflict():
    a = assess(
        "dynatech systems LOGO!",
        "Use on every post that needs the plain white company mark, never on co-branded posts.",
        LIBRARY,
        "logo",
    )
    assert a.name_conflict == {"id": 2, "name": "DynaTech Systems logo"}
    assert any("already named" in m for m in a.blocking)


def test_over_the_length_limit_blocks():
    a = assess("Long note asset", "Use on posts about cloud migration only. " * 20, [], "icon")
    assert any(str(MAX_DESCRIPTION_LENGTH) in m for m in a.blocking)


def test_similarity_ignores_case_punctuation_and_filler_words():
    assert similarity("Only for posts about Microsoft!", "only for the posts about microsoft") > 0.8
    assert similarity("Quarterly results banner", "Voice agents SDK icon") < 0.3


def test_trim_to_limit_cuts_at_a_sentence_and_never_mid_word():
    text = "First sentence is here. " + "word " * 100
    out = trim_to_limit(text, 40)
    assert len(out) <= 40
    assert out == "First sentence is here."
    assert not trim_to_limit("alpha beta gamma delta " * 30, 50).endswith("alph")
