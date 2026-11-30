"""Unit tests for the stitched-fragment defect found and fixed after reviewing
two real generated posts (post 27/28 in this session's live test): the model
was satisfying the "cite a verbatim snippet" grounding rule by pasting the
snippet itself as the visible headline/title text, producing two source
fragments stitched together with no connecting grammar. Covers both the
code-side `_one_statement` check (content_agent.llm_client.check_graphic)
and the `source_type`-driven CTA rule in build_instructions - pure logic, no
API calls, no DB."""
from __future__ import annotations

from research_agent.config import AzureOpenAIConfig
from content_agent.llm_client import ContentLLM, _one_statement, check_graphic

_REAL_BROKEN_HEADLINE = (
    "Tenant private links often block storage events — allow approved Blob events? "
    "Balance event-driven"
)
_REAL_GOOD_HEADLINE = "CPQ Built Within Dynamics 365 Sales"


def test_one_statement_flags_the_real_broken_headline_from_post_27():
    assert _one_statement(_REAL_BROKEN_HEADLINE, "headline") != []


def test_one_statement_allows_a_real_clean_headline():
    assert _one_statement(_REAL_GOOD_HEADLINE, "headline") == []


def test_one_statement_allows_empty_text():
    assert _one_statement("", "headline") == []


def _headline_boxes_graphic(headline: str) -> dict:
    return {
        "headline": headline,
        "boxes": [
            {"title": "Problem", "detail": ""},
            {"title": "Mechanism", "detail": ""},
            {"title": "Outcome", "detail": ""},
        ],
        "bottom_line": "Modernizing starts with knowing which customizations still add value.",
    }


def test_check_graphic_flags_the_real_broken_headline():
    problems = check_graphic(_headline_boxes_graphic(_REAL_BROKEN_HEADLINE), "headline_boxes")
    assert any("headline reads as more than one sentence" in p for p in problems)


def test_check_graphic_accepts_a_clean_headline():
    problems = check_graphic(_headline_boxes_graphic(_REAL_GOOD_HEADLINE), "headline_boxes")
    assert not any("reads as more than one sentence" in p for p in problems)


def test_check_graphic_flags_a_box_title_stitched_from_two_sentences():
    g = _headline_boxes_graphic(_REAL_GOOD_HEADLINE)
    g["boxes"][0]["title"] = "It works. It scales."
    problems = check_graphic(g, "headline_boxes")
    assert any("box 1 title reads as more than one sentence" in p for p in problems)


def test_check_graphic_flags_a_carousel_slide_title_stitched_from_two_sentences():
    g = {
        "headline": "One ERP. Many Plants.",
        "slides": [
            {"title": "It breaks. It scales badly.", "body": "A body with enough words to pass the word count check easily."},
            {"title": "Keep the core the same", "body": "Another body with enough words to pass the word count check easily."},
            {"title": "Let sites flex where needed", "body": "Another body with enough words to pass the word count check easily."},
            {"title": "Ask if it is required", "body": "Another body with enough words to pass the word count check easily."},
        ],
        "cta_line": "Join the case study session at Convergence 2026.",
    }
    problems = check_graphic(g, "carousel")
    assert any("slide 1 title reads as more than one sentence" in p for p in problems)


def test_build_instructions_adds_watch_cta_rule_only_for_video_source():
    config = AzureOpenAIConfig(endpoint="https://example.test", api_key="x", deployment="x", fallback_deployment=None, reasoning_effort=None)
    llm = ContentLLM(config)
    common = dict(
        industry="IT", platform="LinkedIn", topic_name="Example Topic",
        caption="Example caption.", short_brief="Example brief.",
        source_title=None, transcript_excerpt=None, source_page=None,
        tone_rules=None, voice_guide=None, version_count=1,
    )
    video_instructions = llm.build_instructions(**common, source_type="video")
    blog_instructions = llm.build_instructions(**common, source_type="blog")
    none_instructions = llm.build_instructions(**common, source_type="")

    assert "watch the full walkthrough" in video_instructions
    assert "watch the full walkthrough" not in blog_instructions
    assert "watch the full walkthrough" not in none_instructions
