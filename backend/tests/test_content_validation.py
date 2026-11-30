"""Unit tests for content_agent.validation's pure structural-validation and
evidence-check (grounding) functions - no network, no DB, no mocking needed."""
from content_agent import validation


# ---------------------------------------------------------------------------
# Evidence check (grounding)
# ---------------------------------------------------------------------------

def test_verify_facts_accepts_snippet_present_in_source():
    source = "Copilot Managed Runtime lets IT host and operate Copilot-built apps."
    unsupported = validation.verify_facts(["IT host and operate Copilot-built apps"], source)
    assert unsupported == []


def test_verify_facts_is_case_and_whitespace_insensitive():
    source = "Copilot Managed   Runtime for Enterprises keeps IT in control."
    unsupported = validation.verify_facts(["copilot managed runtime for enterprises"], source)
    assert unsupported == []


def test_verify_facts_flags_snippet_not_in_source():
    source = "Copilot Managed Runtime lets IT host and operate Copilot-built apps."
    unsupported = validation.verify_facts(
        ["IT host and operate Copilot-built apps", "cuts deployment costs by 40%"], source
    )
    assert unsupported == ["cuts deployment costs by 40%"]


def test_verify_facts_ignores_blank_snippets():
    assert validation.verify_facts(["", "   "], "anything") == []


# ---------------------------------------------------------------------------
# Hook-fold check
# ---------------------------------------------------------------------------

def test_hook_within_fold_passes():
    caption = "Is your IT team ready for this? Here is some supporting detail that follows."
    assert validation.check_hook_fold(caption, fold_chars=200) is True


def test_hook_past_fold_fails():
    long_hook = "This is a very long opening sentence that just keeps going and going " * 3 + "and finally ends."
    assert validation.check_hook_fold(long_hook, fold_chars=200) is False


def test_hook_fold_empty_caption_fails():
    assert validation.check_hook_fold("", fold_chars=200) is False


# ---------------------------------------------------------------------------
# Paragraph shape
# ---------------------------------------------------------------------------

def test_paragraph_shape_accepts_two_short_paragraphs():
    caption = "First paragraph with one sentence.\n\nSecond paragraph, also short."
    assert validation.check_paragraph_shape(caption) == []


def test_paragraph_shape_flags_single_block():
    caption = "Only one paragraph here with no blank line separating anything else."
    problems = validation.check_paragraph_shape(caption)
    assert any("only 1 paragraph" in p for p in problems)


def test_paragraph_shape_flags_long_paragraph():
    caption = "One. Two. Three. Four sentences in a single paragraph.\n\nA second paragraph."
    problems = validation.check_paragraph_shape(caption)
    assert any("sentences" in p for p in problems)


# ---------------------------------------------------------------------------
# Hashtag relevance (word-overlap check, not a fixed count range)
# ---------------------------------------------------------------------------

def test_hashtag_relevant_when_every_word_appears_in_topic_text():
    topic_text = "Copilot Managed Runtime for Enterprises lets IT host Copilot apps."
    assert validation.is_hashtag_relevant("#CopilotManagedRuntime", topic_text) is True


def test_hashtag_not_relevant_when_a_word_is_missing():
    topic_text = "Copilot Managed Runtime for Enterprises."
    assert validation.is_hashtag_relevant("#CopilotGovernance", topic_text) is False


def test_generic_hashtag_rejected_unless_word_is_in_topic_text():
    assert validation.is_hashtag_relevant("#IT", "Copilot Managed Runtime for Enterprises") is False
    assert validation.is_hashtag_relevant("#IT", "Why IT teams should own Copilot governance") is True


def test_filter_relevant_hashtags_splits_kept_and_dropped():
    topic_text = "Copilot Managed Runtime for Enterprises"
    kept, dropped = validation.filter_relevant_hashtags(
        ["#Copilot", "#CopilotManagedRuntime", "#RandomUnrelatedTag"], topic_text
    )
    assert kept == ["#Copilot", "#CopilotManagedRuntime"]
    assert dropped == ["#RandomUnrelatedTag"]


def test_filter_relevant_hashtags_can_keep_none_or_many():
    topic_text = "Copilot Managed Runtime"
    kept, _ = validation.filter_relevant_hashtags(["#Totally", "#Unrelated"], topic_text)
    assert kept == []


# ---------------------------------------------------------------------------
# normalize_hashtags
# ---------------------------------------------------------------------------

def test_normalize_hashtags_dedupes_case_insensitively_and_caps_at_ceiling():
    raw = ["azure", "#Azure", "Copilot", "IT", "B2B", "Cloud", "Extra", "More", "AndMore"]
    out = validation.normalize_hashtags(raw)
    assert out[0] == "#azure"
    assert len(out) == validation.MAX_HASHTAGS_CEILING
    assert len({t.lower() for t in out}) == len(out)


def test_normalize_hashtags_strips_punctuation_and_spaces():
    assert validation.normalize_hashtags(["Azure AI!"]) == ["#AzureAI"]


# ---------------------------------------------------------------------------
# check_versions - full structural validation pass
# ---------------------------------------------------------------------------

_SOURCE_TEXT = (
    "Copilot Managed Runtime for Enterprises lets Microsoft host and manage the code "
    "created by Copilot. IT keeps operational control."
)

_GOOD_VERSIONS = [
    {
        "caption": (
            "Is your IT team ready to operate apps built by Copilot?\n\n"
            "Copilot Managed Runtime for Enterprises lets Microsoft host and manage that code "
            "while IT keeps operational control.\n\n"
            "Reply with how your team is preparing for this."
        ),
        "image_text": "IT Stays in Control",
        "post_description": "Question hook about readiness.",
        "facts_used": ["Microsoft host and manage the code", "IT keeps operational control"],
    },
    {
        "caption": (
            "IT should own how Copilot-built apps run in production.\n\n"
            "Copilot Managed Runtime for Enterprises keeps that operational control with IT "
            "instead of scattering it elsewhere.\n\n"
            "Share your take if this matters to your stack."
        ),
        "image_text": "Own Your Copilot Apps",
        "post_description": "Bold claim about IT ownership.",
        "facts_used": ["IT keeps operational control"],
    },
    {
        "caption": (
            "Teams often lose track of apps Copilot generates for them.\n\n"
            "Copilot Managed Runtime for Enterprises gives Microsoft a way to host and manage "
            "that code so oversight does not slip.\n\n"
            "Tell us about a time this happened on your team."
        ),
        "image_text": "Restore Oversight Fast",
        "post_description": "Problem to solution about lost visibility.",
        "facts_used": ["Microsoft host and manage the code"],
    },
]


def test_check_versions_accepts_well_formed_distinct_versions():
    kept, problems = validation.check_versions(_GOOD_VERSIONS, 3, _SOURCE_TEXT, is_first_attempt=True)
    assert problems == []
    assert len(kept) == 3
    assert all(k["unsupported_snippets"] == [] for k in kept)


def test_check_versions_flags_boilerplate_opener():
    versions = [dict(v) for v in _GOOD_VERSIONS]
    versions[0] = dict(versions[0])
    versions[0]["caption"] = "This blog introduces Copilot Managed Runtime.\n\nMore detail here.\n\nMore."
    _, problems = validation.check_versions(versions, 3, _SOURCE_TEXT, is_first_attempt=True)
    assert any("banned generic opener" in p for p in problems)


def test_check_versions_flags_generic_closing():
    versions = [dict(v) for v in _GOOD_VERSIONS]
    versions[0] = dict(versions[0])
    versions[0]["caption"] = versions[0]["caption"].rsplit("\n\n", 1)[0] + "\n\nReview these updates."
    _, problems = validation.check_versions(versions, 3, _SOURCE_TEXT, is_first_attempt=True)
    assert any("generic closing" in p for p in problems)


def test_check_versions_flags_unsupported_fact_on_first_attempt_but_keeps_the_version():
    versions = [dict(v) for v in _GOOD_VERSIONS]
    versions[0] = dict(versions[0])
    versions[0]["facts_used"] = ["cuts deployment costs by 40 percent"]
    kept, problems = validation.check_versions(versions, 3, _SOURCE_TEXT, is_first_attempt=True)
    assert any("claims facts not found" in p for p in problems)
    assert len(kept) == 3
    assert kept[0]["unsupported_snippets"] == ["cuts deployment costs by 40 percent"]


def test_check_versions_does_not_demand_retry_for_unsupported_facts_on_final_attempt():
    versions = [dict(v) for v in _GOOD_VERSIONS]
    versions[0] = dict(versions[0])
    versions[0]["facts_used"] = ["cuts deployment costs by 40 percent"]
    _, problems = validation.check_versions(versions, 3, _SOURCE_TEXT, is_first_attempt=False)
    assert not any("claims facts not found" in p for p in problems)


def test_check_versions_flags_duplicate_sentence_across_versions():
    versions = [dict(v) for v in _GOOD_VERSIONS]
    shared_sentence = "This exact sentence appears in more than one version of this post."
    versions[0] = dict(versions[0])
    versions[0]["caption"] = versions[0]["caption"] + "\n\n" + shared_sentence
    versions[1] = dict(versions[1])
    versions[1]["caption"] = versions[1]["caption"] + "\n\n" + shared_sentence
    _, problems = validation.check_versions(versions, 3, _SOURCE_TEXT, is_first_attempt=True)
    assert any("repeats a sentence" in p for p in problems)


def test_check_versions_drops_entries_missing_required_fields():
    versions = [dict(v) for v in _GOOD_VERSIONS]
    versions[0] = {"caption": "", "image_text": "", "post_description": "", "facts_used": []}
    kept, problems = validation.check_versions(versions, 3, _SOURCE_TEXT, is_first_attempt=True)
    assert len(kept) == 2
    assert any("empty caption" in p for p in problems)


def test_check_versions_allows_a_single_version():
    kept, problems = validation.check_versions(_GOOD_VERSIONS[:1], 1, _SOURCE_TEXT, is_first_attempt=True)
    assert problems == []
    assert len(kept) == 1
