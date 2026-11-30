"""Unit tests for content_agent.validation.trim_words - pure logic, no API
calls. Covers the fix for a real visual defect: image_text_from() joins a
headline and a supporting line with "\\n", then trim_words() used to cut the
combined text at a flat word count with no sentence-boundary awareness,
chopping the supporting line off mid-sentence (seen live in two generated
images - Post 29 v2 and Post 30 v2, confirmed by inspecting the actual
rendered PNGs). The fix: a realistic combined budget (36, not 14 - a
headline alone can already be 14 words) plus a sentence-boundary backoff,
mirroring trim_chars's existing approach."""
from __future__ import annotations

from content_agent.validation import MAX_IMAGE_TEXT_WORDS, trim_words

# The exact strings from Post 30 v2 that rendered truncated mid-sentence
# under the old 14-word budget.
_REAL_HEADLINE = "Copilot is the new OS for work"
_REAL_SUPPORT = "Sellers can act from Copilot while keeping their existing Salesforce permissions."
_REAL_COMBINED = f"{_REAL_HEADLINE}\n{_REAL_SUPPORT}"


def test_real_post_30_combo_fits_whole_under_the_new_budget():
    # This is the actual fix for the reported defect: under the old 14-word
    # budget this always got cut off; under the new 36-word budget the
    # whole headline + supporting line fits with nothing dropped or cut.
    result = trim_words(_REAL_COMBINED, MAX_IMAGE_TEXT_WORDS)
    assert result == _REAL_COMBINED
    assert "Salesforce permissions." in result


def test_short_text_under_the_limit_is_unchanged():
    assert trim_words("A short headline", 14) == "A short headline"


def test_overflow_backs_off_to_the_last_full_sentence_not_mid_word():
    # Artificially tight budget to force the overflow path: the headline's
    # own sentence end falls inside the kept window, so the whole unfinished
    # second line is dropped rather than shown cut off.
    text = "Copilot is the new OS for work.\nSellers can act from Copilot while keeping permissions."
    result = trim_words(text, 8)
    assert result == "Copilot is the new OS for work."
    assert "Sellers" not in result


def test_overflow_with_no_sentence_end_backs_off_to_a_full_word():
    text = "one two three four five six seven eight nine ten"
    result = trim_words(text, 4)
    assert result == "one two three four"
    # never ends mid-word
    assert not result.endswith((",", ";", ":", "-"))


def test_never_ends_mid_word_even_when_backing_off():
    text = "This is a reasonably long headline without any punctuation at all here"
    result = trim_words(text, 5)
    assert result == "This is a reasonably long"
