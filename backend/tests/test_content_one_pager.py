"""One-pagers only (18 Dec 2026): the Content agent's one-pager rules, the fixes code makes instead of asking the
model again, the targeted retry and Regenerate's "write something new". No network, no database, no model: the model
is a fake that returns prepared answers."""
from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from content_agent import llm_client as lc
from content_agent import validation
from content_agent.llm_client import (
    ContentLLM,
    SourcePage,
    _one_statement,
    check_caption_house,
    check_graphic,
    resolve_layout,
    tidy_graphic,
    tidy_visual_direction,
)
from research_agent.config import AzureOpenAIConfig

CONFIG = AzureOpenAIConfig(endpoint="https://example.test", api_key="x", deployment="x", fallback_deployment=None,
                           reasoning_effort=None)

URL = "https://www.microsoft.com/blog/phishing-agent"
PAGE = ("The agent continuously scans public Power Pages sites and identifies suspicious behavior. Admins review "
        "every detection in the Power Platform admin center and can restore a site with one click.")
SOURCES = [{"source": "Power Pages blog", "title": "Phishing detection agent for Power Pages", "url": URL,
            "published": "2026-12-12", "is_primary": True}]
TOPIC = dict(
    industry="IT", platform="LinkedIn", topic_name="Phishing detection agent for Power Pages",
    caption="Power Pages adds a security agent that scans public sites for phishing.",
    short_brief="A built-in security agent finds phishing pages on public Power Pages sites and acts on them.",
    source_link=URL, tone_rules=None, voice_guide=None, version_count=1, layout="one_pager",
)

CAPTION = (
    "Fake login pages now get caught before your customers see them.\n\n"
    "Power Pages adds a built-in security agent that scans public sites around the clock and acts the moment it "
    "finds a phishing page.\n\n"
    "Admins get clear alerts and can restore a site flagged by mistake.\n\n"
    "At DynaTech Systems, we help teams secure their Power Pages sites. Connect with us to get started."
)
GRAPHIC = {
    "headline": "Phishing Detection for Power Pages: Safer Public Sites by Default",
    "subheadline": "A built-in security agent finds and blocks phishing pages on your public Power Pages sites.",
    "boxes": [], "bottom_line": "", "slides": [], "details": [],
    "sections": [
        {"title": "Overview", "bullets": [],
         "body": "Power Pages now includes a security agent for public sites. It scans them continuously and acts on "
                 "phishing pages before they reach users."},
        {"title": "Key Capabilities", "body": "", "bullets": [
            "Always-on scanning: Public sites are checked around the clock.",
            "Immediate action: Confirmed phishing pages are taken down at once.",
            "Clear alerts: Admins see every detection in one admin center."]},
        {"title": "Key Benefits", "body": "", "bullets": [
            "Trusted portals: Visitors are not sent to fake login pages.",
            "Less manual work: No waiting for outside reports.",
            "Quick recovery: Restore a site flagged by mistake with one click."]},
        {"title": "Why It Matters", "bullets": [],
         "body": "Your public sites stay trusted without extra work for your team."},
    ],
    "cta_line": "Want safer Power Pages sites? Let's talk.",
}
GOOD = {
    "layout": "one_pager",
    "hashtags": ["PowerPages", "Phishing", "Security"],
    "versions": [{
        "caption": CAPTION,
        "graphic": GRAPHIC,
        "visual_direction": {"eye_catcher_needed": False, "eye_catcher_text": "",
                             "primary_visual": "A Power Pages admin screen listing a flagged phishing page",
                             "avoid": []},
        "citations": [],
        "missing_info": [],
        "post_description": "Announcement hook about fake login pages.",
    }],
}


def _pages(url: str) -> SourcePage | None:
    return SourcePage(url=URL, title="t", text=PAGE) if url == URL else None


class _FakeResponses:
    def __init__(self, answers: list[dict]):
        self.answers = [copy.deepcopy(a) for a in answers]
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        payload = self.answers.pop(0)
        item = SimpleNamespace(type="function_call", name=kwargs["tool_choice"]["name"], arguments=json.dumps(payload))
        return SimpleNamespace(output=[item])


def _content(answers: list[dict]) -> tuple[ContentLLM, _FakeResponses]:
    llm = ContentLLM(CONFIG)
    fake = _FakeResponses(answers)
    llm._client = SimpleNamespace(responses=fake)
    return llm, fake


def _answer(change) -> dict:
    answer = copy.deepcopy(GOOD)
    change(answer["versions"][0])
    return answer


# ---- one-pagers only ------------------------------------------------------------------------------------------------
def test_every_request_resolves_to_a_one_pager():
    assert lc.ENABLED_LAYOUTS == ("one_pager",)
    for asked in ("auto", None, "", "carousel", "headline_boxes", "event_or_webinar", "one_pager"):
        assert resolve_layout(asked) == "one_pager"


def test_the_api_offers_only_one_pagers():
    from app.routers.content import GenerateContentRequest, get_content_config

    cfg = get_content_config()
    assert cfg["layouts"] == ["one_pager"] and cfg["default_layout"] == "one_pager"
    assert GenerateContentRequest(topic_ids=[1]).layout == "auto"
    assert GenerateContentRequest(topic_ids=[1], layout="one_pager").layout == "one_pager"
    with pytest.raises(ValidationError):
        GenerateContentRequest(topic_ids=[1], layout="carousel")


# ---- the prompt's examples obey the code's own checks ---------------------------------------------------------------
def _example_graphics(text: str) -> list[dict]:
    graphics: list[dict] = []
    section: dict | None = None
    for line in text.splitlines():
        if line.startswith("headline: "):
            graphics.append({"headline": line[len("headline: "):], "subheadline": "", "sections": [], "cta_line": ""})
        elif line.startswith("subheadline: "):
            graphics[-1]["subheadline"] = "" if line.endswith("(empty)") else line[len("subheadline: "):]
        elif line.startswith("  - "):
            title, _, body = line[4:].partition(": ")
            section = {"title": title, "body": body, "bullets": []}
            graphics[-1]["sections"].append(section)
        elif line.startswith("      * "):
            section["bullets"].append(line[8:])
        elif line.startswith("cta_line: "):
            graphics[-1]["cta_line"] = line[len("cta_line: "):]
    return graphics


def _example_captions(text: str) -> list[str]:
    captions: list[list[str]] = []
    for line in text.splitlines():
        if line.startswith("  Caption "):
            captions.append([])
        elif captions and line.startswith("    "):
            captions[-1].append(line[4:])
        elif captions and not line.strip():
            captions[-1].append("")
    return ["\n".join(c).strip() for c in captions]


def test_marketings_one_pager_examples_pass_the_one_pager_checks():
    graphics = _example_graphics(lc._EXAMPLES["one_pager"])
    assert len(graphics) == 2
    for g in graphics:
        assert check_graphic(g, "one_pager") == []
        assert lc._wc(lc.graphic_text(g)) <= lc.ONE_PAGER_TOTAL_MAX_WORDS


def test_marketings_one_pager_captions_pass_the_caption_checks():
    captions = _example_captions(lc._EXAMPLES["one_pager"])
    assert len(captions) == 3
    for caption in captions:
        assert check_caption_house(caption, "one_pager") == []
        assert validation.check_single_caption(caption) == []


def test_two_short_complete_sentences_are_fine_in_a_headline_but_not_a_fragment():
    assert _one_statement("One ERP. Many Plants.", "headline", max_sentences=2) == []
    assert _one_statement("Want safer portals? Let's talk.", "cta_line", max_sentences=2) == []
    assert _one_statement("Scans every site. Balance event-driven", "headline", max_sentences=2) != []
    assert _one_statement("It works. It scales.", "box 1 title") != []  # titles stay one statement


def test_word_counts_skip_dashes_and_symbols():
    assert lc._wc("Copilot Studio — Smarter Agents & More") == 5


# ---- what code fixes instead of asking again ------------------------------------------------------------------------
def test_tidy_graphic_empties_unused_fields_and_cleans_bullets():
    messy = copy.deepcopy(GRAPHIC)
    messy["bottom_line"] = "A takeaway the one-pager does not use."
    messy["boxes"] = [{"title": "A box", "detail": ""}]
    messy["sections"][1]["bullets"] = ["- Always-on scanning: Checked around the clock.", "  ", "2. Immediate action: Acted on."]
    messy["sections"].append({"title": "", "body": "", "bullets": []})
    g = tidy_graphic(messy, "one_pager")
    assert g["bottom_line"] == "" and g["boxes"] == [] and len(g["sections"]) == 4
    assert g["sections"][1]["bullets"] == ["Always-on scanning: Checked around the clock.", "Immediate action: Acted on."]


def test_tidy_visual_direction_makes_the_eye_catcher_consistent():
    assert tidy_visual_direction({"eye_catcher_needed": True, "eye_catcher_text": " "})["eye_catcher_needed"] is False
    vd = tidy_visual_direction({"eye_catcher_needed": False, "eye_catcher_text": "NEW", "primary_visual": "x"})
    assert (vd["eye_catcher_needed"], vd["eye_catcher_text"]) == (False, "")
    vd = tidy_visual_direction({"eye_catcher_needed": True, "eye_catcher_text": "NOW AVAILABLE", "primary_visual": "x"})
    assert (vd["eye_catcher_needed"], vd["eye_catcher_text"]) == (True, "NOW AVAILABLE")


# ---- the Content agent ----------------------------------------------------------------------------------------------
def test_a_good_one_pager_takes_one_call_with_a_one_pager_only_prompt():
    llm, fake = _content([GOOD])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 1
    instructions = fake.calls[0]["instructions"]
    assert "LAYOUT CARD - one_pager" in instructions and "LAYOUT CARD - carousel" not in instructions
    assert "Microsoft Solutions Partner" in instructions and "Gold Partner" not in instructions
    assert "how DynaTech Systems helps with this exact topic" in instructions
    assert "Never a human face" in instructions
    assert v["layout"] == "one_pager" and v["graphic"]["contact"] == lc.CONTACT_LINE
    assert any("human faces" in a for a in v["visual_direction"]["avoid"])
    assert v["hashtags"] == ["#PowerPages", "#Phishing", "#Security"]
    assert v["validation_warnings"] == []


def test_fixable_slips_cost_no_second_call():
    def slips(version):
        version["graphic"]["bottom_line"] = "Not used on a one-pager."
        version["graphic"]["sections"][1]["bullets"][0] = "- Always-on scanning: Public sites are checked."
        version["visual_direction"]["eye_catcher_needed"] = True  # but no badge text

    llm, fake = _content([_answer(slips)])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 1
    assert v["graphic"]["bottom_line"] == ""
    assert v["graphic"]["sections"][1]["bullets"][0] == "Always-on scanning: Public sites are checked."
    assert v["visual_direction"]["eye_catcher_needed"] is False


def test_too_few_hashtags_are_topped_up_from_the_products_named_not_asked_again():
    answer = copy.deepcopy(GOOD)
    answer["hashtags"] = ["Security", "MadeUpTrend"]
    llm, fake = _content([answer])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 1
    assert v["hashtags"] == ["#Security", "#PowerPages", "#PowerPlatform"]  # Power Platform is named in source 1


def test_a_one_word_product_name_is_a_relevant_hashtag():
    text = "BigQuery mirroring for Power BI via Fabric keeps OneLake replicas fresh"
    assert validation.is_hashtag_relevant("#BigQuery", text) and validation.is_hashtag_relevant("#OneLake", text)
    assert not validation.is_hashtag_relevant("#BigData", text)


def test_the_retry_shows_the_first_answer_and_the_broken_rules():
    long_headline = "Phishing Detection for Power Pages Keeps Every Public Site Safe From Fake Login Pages All Day"
    first = _answer(lambda v: v["graphic"].__setitem__("headline", long_headline))
    llm, fake = _content([first, GOOD])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 2
    retry_input = fake.calls[1]["input"]
    assert "Your previous answer was:" in retry_input and f'"headline": "{long_headline}"' in retry_input
    assert "headline has 16 words; the limit is 14" in retry_input
    assert v["graphic"]["headline"] == GRAPHIC["headline"]


def test_a_worse_second_answer_does_not_replace_the_first():
    long_headline = "Phishing Detection for Power Pages Keeps Every Public Site Safe From Fake Login Pages All Day"
    first = _answer(lambda v: v["graphic"].__setitem__("headline", long_headline))

    def worse(version):
        version["graphic"]["headline"] = long_headline
        version["graphic"]["sections"] = version["graphic"]["sections"][:2]
        version["graphic"]["cta_line"] = ""

    llm, fake = _content([first, _answer(worse)])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 2
    assert len(v["graphic"]["sections"]) == 4 and v["graphic"]["cta_line"] == GRAPHIC["cta_line"]
    assert any("headline has 16 words" in w for w in v["validation_warnings"])


def test_regenerate_gets_the_next_angle_and_sees_the_existing_versions():
    llm, fake = _content([GOOD])
    existing = [{"headline": "Old headline one", "hook": "First hook."}, {"headline": "Old headline two", "hook": ""}]
    llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages, existing_versions=existing)
    assert f"Hook angle for this version: {lc._ANGLES[2]}" in fake.calls[0]["instructions"]
    sent = fake.calls[0]["input"]
    assert "already has these versions" in sent
    assert "Old headline one | first line: First hook." in sent and "Old headline two" in sent


def test_section_titles_are_labels_that_need_no_citation():
    from content_agent import citations as cites

    lines = cites.graphic_lines(GRAPHIC)
    numbered = cites.read_sources(SOURCES, _pages)
    c = cites.check([], lines, numbered, "version 1")
    assert not any("'Overview'" in n or "'Key Capabilities'" in n for n in c.notes)
    statuses = {x["text"]: x["status"] for x in cites.for_lines(c.entries, lines)}
    assert statuses["Overview"] == statuses["Why It Matters"] == "own_words"
    assert statuses[GRAPHIC["headline"]] == "unconfirmed"  # a real line with no entry still shows


def test_a_repeated_sentence_is_quoted_so_the_model_knows_what_to_reword():
    close = "At DynaTech Systems, we help teams secure their Power Pages sites."
    versions = [{"caption": f"Hook {i}.\n\nA detail line for version {i} here.\n\n{close}", "image_text": "x",
                 "post_description": "d", "facts_used": []} for i in (1, 2)]
    _, problems = validation.check_versions(versions, 2, "", is_first_attempt=True)
    assert any("repeats a sentence" in p and close in p for p in problems)


def test_the_edit_agent_names_the_right_partner_level():
    from content_agent.edit_client import SYSTEM_PROMPT

    assert "Microsoft Solutions Partner" in SYSTEM_PROMPT and "Gold Partner" not in SYSTEM_PROMPT
