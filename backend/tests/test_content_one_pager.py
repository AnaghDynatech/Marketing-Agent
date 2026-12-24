"""One-pagers only (18 Dec 2026), in the structure of Marketing's guidelines (21 Dec 2026): the Content agent's one-pager
rules, the fixes code makes instead of asking the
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
from content_agent.rules import ContentRules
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
from agent_fakes import agent_db  # noqa: F401  (the content config reads the versions setting from the database)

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
    tone_rules=None, voice_guide=None, version_count=1, layout="one_pager",
)

CAPTION = (
    "Fake login pages now get caught before your customers see them.\n\n"
    "Power Pages adds a built-in security agent that scans public sites around the clock and acts the moment it "
    "finds a phishing page. Visitors are protected before they ever type a password into a fake form.\n\n"
    "Admins get clear alerts that name the page and the reason, and they can restore a site flagged by mistake in "
    "one step.\n\n"
    "At DynaTech Systems, we help teams secure their Power Pages sites. Connect with us to get started."
)
GRAPHIC = {
    "headline": "Phishing Detection for Power Pages",
    "subheadline": "A built-in security agent keeps fake login pages off your public sites.",
    "intro": "Fake login pages on public sites put your visitors at risk. Power Pages now includes a security agent "
             "that scans public sites continuously and acts on phishing pages before they reach users.",
    "boxes": [], "bottom_line": "", "slides": [], "details": [],
    "sections": [
        {"title": "The Challenges It Solves", "body": "", "bullets": [
            "Fake login pages: Phishing pages can hide on public portals.",
            "Late detection: Waiting for outside reports leaves sites exposed.",
            "Slow response: Admins need clear alerts to act quickly.",
            "Sites flagged by mistake: A legitimate site needs a quick way back.",
            "Hard to spot: Visitors struggle to tell a fake sign-in page from the real one."]},
        {"title": "How Power Pages Helps", "body": "", "bullets": [
            "Always-on scanning: Public sites are checked around the clock.",
            "Immediate action: Confirmed phishing pages are taken down at once.",
            "Clear alerts: Admins see every detection in one admin center.",
            "Quick recovery: Restore a site flagged by mistake with one click.",
            "Peace of mind: Security runs in the background while teams focus on their work."]},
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


def test_the_api_offers_only_one_pagers(agent_db):
    from app.routers.content import GenerateContentRequest, get_content_config

    cfg = get_content_config()
    assert cfg["layouts"] == ["one_pager"] and cfg["default_layout"] == "one_pager"
    assert GenerateContentRequest(topic_ids=[1]).layout == "auto"
    assert GenerateContentRequest(topic_ids=[1], layout="one_pager").layout == "one_pager"
    with pytest.raises(ValidationError):
        GenerateContentRequest(topic_ids=[1], layout="carousel")


def test_posts_have_one_version_unless_more_are_asked_for(agent_db, monkeypatch):
    from app.routers.content import get_content_config
    from content_agent.config import load_config

    monkeypatch.delenv("CONTENT_VERSIONS_PER_POST", raising=False)
    assert load_config().versions_per_post == 1 and get_content_config()["default_versions_per_post"] == 1
    monkeypatch.setenv("CONTENT_VERSIONS_PER_POST", "9")
    assert get_content_config()["default_versions_per_post"] == 5  # kept within what Generate allows


# ---- the prompt's examples obey the code's own checks ---------------------------------------------------------------
def _example_graphics(text: str) -> list[dict]:
    graphics: list[dict] = []
    section: dict | None = None
    for line in text.splitlines():
        if line.startswith("headline: "):
            graphics.append({"headline": line[len("headline: "):], "subheadline": "", "intro": "", "sections": [],
                             "cta_line": ""})
        elif line.startswith("subheadline: "):
            graphics[-1]["subheadline"] = "" if line.endswith("(empty)") else line[len("subheadline: "):]
        elif line.startswith("intro: "):
            graphics[-1]["intro"] = line[len("intro: "):]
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
        assert lc.ONE_PAGER_TARGET_WORDS[0] <= lc._wc(lc.graphic_text(g)) <= lc.ONE_PAGER_TOTAL_MAX_WORDS
        assert [len(sec["bullets"]) in lc.ONE_PAGER_ITEMS_ASKED for sec in g["sections"]] == [True, True]


def test_marketings_one_pager_captions_pass_the_caption_checks():
    captions = _example_captions(lc._EXAMPLES["one_pager"])
    assert len(captions) == 4
    assert captions[0].startswith("The most expensive repair is the one you didn't see coming.")
    for caption in captions:
        # At least 30 words since 24 Dec 2026, and no most: Marketing's examples pass every caption check.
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
    assert g["bottom_line"] == "" and g["boxes"] == [] and len(g["sections"]) == 2 and g["intro"] == GRAPHIC["intro"]
    assert tidy_graphic(GRAPHIC, "carousel")["intro"] == ""  # only the one-pager has an introduction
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
    assert "- caption close - " in instructions and "- footer (cta_line) - " in instructions
    assert "at most 12 words" in instructions
    assert "Never a human face" in instructions and "Never a real product screenshot" in instructions
    assert v["layout"] == "one_pager" and v["graphic"]["contact"] == "dynatechconsultancy.com"
    assert v["caption"] == CAPTION  # no source link in the caption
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
    assert "headline (the title) has 16 words; the limit is 10" in retry_input
    assert v["graphic"]["headline"] == GRAPHIC["headline"]


def test_a_worse_second_answer_does_not_replace_the_first():
    long_headline = "Phishing Detection for Power Pages Keeps Every Public Site Safe From Fake Login Pages All Day"
    first = _answer(lambda v: v["graphic"].__setitem__("headline", long_headline))

    def worse(version):
        version["graphic"]["headline"] = long_headline
        version["graphic"]["sections"] = version["graphic"]["sections"][:1]
        version["graphic"]["cta_line"] = ""

    llm, fake = _content([first, _answer(worse)])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 2
    assert len(v["graphic"]["sections"]) == 2 and v["graphic"]["cta_line"] == GRAPHIC["cta_line"]
    assert any("headline (the title) has 16 words" in w for w in v["validation_warnings"])


def test_regenerate_gets_the_next_angle_and_sees_the_existing_versions():
    llm, fake = _content([GOOD])
    existing = [{"headline": "Old headline one", "hook": "First hook."}, {"headline": "Old headline two", "hook": ""}]
    llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages, existing_versions=existing)
    k = lc.rotation_seed(TOPIC["topic_name"]) + 2  # two versions already: the next styles
    instructions = fake.calls[0]["instructions"]
    assert f"\nVERSION\n- hook angle - {lc._ANGLES[k % len(lc._ANGLES)]}\n" in instructions
    assert f"- caption close - {lc._CLOSES[k % len(lc._CLOSES)]}\n" in instructions
    sent = fake.calls[0]["input"]
    assert "already has these versions" in sent
    assert "Old headline one | first line: First hook." in sent and "Old headline two" in sent


def test_section_titles_are_labels_that_need_no_citation():
    from content_agent import citations as cites

    lines = cites.graphic_lines(GRAPHIC)
    numbered = cites.read_sources(SOURCES, _pages)
    c = cites.check([], lines, numbered, "version 1")
    assert not any("'The Challenges It Solves'" in n or "'How Power Pages Helps'" in n for n in c.notes)
    statuses = {x["text"]: x["status"] for x in cites.for_lines(c.entries, lines)}
    assert statuses["The Challenges It Solves"] == statuses["How Power Pages Helps"] == "own_words"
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


# ---- caption length, product name, repeated items (21 Dec 2026) ------------------------------------------------------
def test_a_long_caption_or_a_long_sentence_is_sent_back():
    long_caption = CAPTION.replace("Admins get clear alerts", "Admins get clear alerts by email, in Teams and in the "
                                   "admin center, and every alert says which site, which page and which rule found "
                                   "it, so nobody has to dig through logs to see what happened and what to do next") \
        + "\n\nThere is much more, and we could keep going about every other detail the source names here."
    problems = check_caption_house(long_caption, "one_pager")
    assert not any("words; keep it to" in p for p in problems)  # no most since 24 Dec 2026
    assert any("a caption sentence has" in p and "about 22 words" in p for p in problems)
    capped = check_caption_house(long_caption, "one_pager", ContentRules(caption_words=(80, 130)))
    assert any("words; keep it to 130 at most (aim for 85 to 110)" in p for p in capped)
    assert check_caption_house(CAPTION, "one_pager") == []


def test_a_caption_under_30_words_is_sent_back():
    """At least 30 words, the bare minimum (the user, 24 Dec 2026), the hook and the close included; no most."""
    blocks = CAPTION.split("\n\n")
    short = "\n\n".join([blocks[0], blocks[-1]])
    assert lc._wc(short) < 30 <= lc._wc(CAPTION)
    assert f"caption is {lc._wc(short)} words; it needs at least 30" in check_caption_house(short, "one_pager")


def test_the_title_or_subtitle_names_the_product_as_the_sources_do():
    source = f"{TOPIC['caption']}\n{PAGE}"
    assert lc.check_product_name("Power Pages", GRAPHIC, source) == []
    assert lc.check_product_name("", GRAPHIC, source) == []  # an industry insight names no product
    assert any("must name the product" in p for p in lc.check_product_name("Power Platform admin center", GRAPHIC,
                                                                           source))
    assert any("not how the sources name it" in p for p in lc.check_product_name("Application Insights", GRAPHIC,
                                                                                source))


def test_a_one_pager_whose_title_drops_the_product_is_asked_once_more():
    first = copy.deepcopy(GOOD)
    first["product_name"] = "Power Platform admin center"
    second = copy.deepcopy(GOOD)
    second["product_name"] = "Power Pages"
    llm, fake = _content([first, second])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 2
    assert 'must name the product exactly as the sources do: "Power Platform admin center"' in fake.calls[1]["input"]
    assert v["validation_warnings"] == []
    assert "product_name" in lc._tool_schema("one_pager")["parameters"]["required"]


def test_items_that_make_the_same_point_are_flagged():
    # Version 156 (18 Dec 2026) listed custom Server Logic messages and custom Liquid messages as two capabilities.
    repeat = {"title": "Key Capabilities", "body": "", "bullets": [
        "Server Logic Logs: include custom Server Logic messages, including warnings and errors.",
        "Liquid Template Logs: send custom messages from Liquid templates to Application Insights.",
        "Request Analysis: review request durations and response status codes to find slow requests.",
    ]}
    found = lc.repeated_items([repeat], "Send Power Pages Server Logs To Application Insights")
    assert found == ["section 1 item 1 and section 1 item 2 make the same point; merge them or replace one with a "
                     "different point from the sources"]
    # Section 2 answering a challenge from Section 1 in related words is fine; the same item twice is not.
    assert lc.repeated_items(GRAPHIC["sections"], GRAPHIC["headline"]) == []
    twice = copy.deepcopy(GRAPHIC["sections"])
    twice[1]["bullets"][0] = twice[0]["bullets"][0]
    assert any("section 1 item 1 and section 2 item 1" in p for p in lc.repeated_items(twice, GRAPHIC["headline"]))


# ---- Section 1's icons ----------------------------------------------------------------------------------------------
def test_the_schema_lets_each_section_pick_icons_from_the_icon_list():
    sections = lc._tool_schema("one_pager")["parameters"]["properties"]["versions"]["items"]["properties"]["graphic"][
        "properties"]["sections"]["items"]
    icons = sections["properties"]["icons"]
    assert "icons" in sections["required"] and icons["items"]["enum"] == list(lc.SECTION_ICONS)
    assert "circle-check" not in lc.SECTION_ICONS and "shield-check" in lc.SECTION_ICONS


def test_tidy_keeps_section_1s_valid_icons_in_step_with_its_items():
    g = copy.deepcopy(GRAPHIC)
    g["sections"][0]["bullets"] = ["Fake login pages: Hidden.", "  ", "Late detection: Slow.", "Slow response: Late."]
    g["sections"][0]["icons"] = ["shield-check", "clock", "made-up", "circle-check", "extra"]
    g["sections"][1]["icons"] = ["bolt", "clock"]
    tidy = tidy_graphic(g, "one_pager")
    assert tidy["sections"][0]["bullets"] == ["Fake login pages: Hidden.", "Late detection: Slow.", "Slow response: Late."]
    assert tidy["sections"][0]["icons"] == ["shield-check", "", ""]  # the blank item's icon went with it
    assert tidy["sections"][1]["icons"] == []  # Section 2 gets check marks
    no_icons = tidy_graphic(GRAPHIC, "one_pager")
    assert [sec["icons"] for sec in no_icons["sections"]] == [[], []]


def test_the_layout_card_and_examples_ask_for_one_icon_per_section_1_item():
    card = lc._LAYOUT_CARDS["one_pager"]
    assert "`icons`: one icon per item" in card and "Its `icons` stay empty" in card
    example = lc._EXAMPLES["one_pager"]
    lines = [line.strip()[len("icons: "):].split(", ") for line in example.splitlines()
             if line.strip().startswith("icons: ")]
    graphics = _example_graphics(example)
    assert len(lines) == len(graphics) == 2
    for names, graphic in zip(lines, graphics):
        assert len(names) == len(graphic["sections"][0]["bullets"]) and set(names) <= set(lc.SECTION_ICONS)


# ---- Marketing's review of the improved one-pagers (21 Dec 2026) ---------------------------------------------------
def _with_items(counts: tuple[int, int]) -> dict:
    """GRAPHIC with each section cut (or padded with distinct items) to the given number of items."""
    extra = ["Audit trail: Every detection is logged for later review by the security team.",
             "Fewer tickets: Support teams spend less time on phishing reports from customers.",
             "Brand trust: Partners keep relying on your portal for their daily orders."]
    g = copy.deepcopy(GRAPHIC)
    for sec, n in zip(g["sections"], counts):
        sec["bullets"] = (sec["bullets"] + extra)[:n]
    return g


def test_sections_need_5_or_6_items_and_4_only_with_the_thin_source_note():
    def count_problems(counts, notes):
        return [p for p in check_graphic(_with_items(counts), "one_pager", notes) if " items; use 5 or 6" in p]

    assert count_problems((5, 5), []) == [] and count_problems((6, 6), []) == [] and count_problems((5, 6), []) == []
    four = count_problems((4, 5), [])
    assert len(four) == 1 and "section 1 has 4 items" in four[0] and "Source gives only 4 distinct points." in four[0]
    assert count_problems((4, 4), ["Source gives only 4 distinct points."]) == []
    assert len(count_problems((3, 5), ["Source gives only 3 distinct points."])) == 1  # fewer than 4: never
    assert len(count_problems((5, 7), [])) == 1
    assert count_problems((4, 4), None) == []  # no notes known (an edit): only the 4 to 6 range is checked


def test_a_benefit_or_advice_under_a_challenges_heading_is_sent_back():
    # The Improved sheet (21 Dec 2026): BigQuery's challenges were benefits, CI/CD's were advice.
    g = copy.deepcopy(GRAPHIC)
    g["sections"][0]["bullets"][1] = "No warehouse rebuilds: Analyze your data where it already lives."
    g["sections"][0]["bullets"][2] = "Version control: Keep every agent definition in one shared place."
    problems = lc.placement_problems(g["sections"])
    assert [p.split(" (")[0] for p in problems] == ["section 1 item 2", "section 1 item 3"]
    assert all("reads like a benefit or advice, not a challenge" in p for p in problems)
    g["sections"][0]["title"] = "Key Capabilities"  # the same items are fine as capabilities
    assert lc.placement_problems(g["sections"]) == []
    assert lc.placement_problems(GRAPHIC["sections"]) == []


def test_a_release_status_or_a_limit_in_section_2_is_sent_back():
    # The Improved sheet: "Service Agent preview", "Preview scope" and "Future plans" under "How it helps".
    g = copy.deepcopy(GRAPHIC)
    g["sections"][1]["bullets"][0] = "Preview scope: The agent is in public preview for selected regions."
    g["sections"][1]["bullets"][2] = "Future plans: More languages are planned for next year."
    g["sections"][1]["bullets"][3] = "Narrow reach: The agent supports only English sites today."
    problems = lc.placement_problems(g["sections"])
    assert len(problems) == 3 and all("names a release status or a limit" in p for p in problems)
    assert '"Preview"' in problems[0] and '"Future"' in problems[1] and '"supports only"' in problems[2]


def test_competitor_names_are_kept_out_of_the_product_name_and_the_picture_brief():
    source = "Mirroring for Google BigQuery in Microsoft Fabric"
    assert any("Mirroring in Microsoft Fabric" in p for p in lc.check_product_name("Mirroring for Google BigQuery",
                                                                                   GRAPHIC, source))
    vd = {"eye_catcher_needed": False, "eye_catcher_text": "",
          "primary_visual": "Data flowing from an AWS bucket into OneLake", "avoid": ["AWS or Google logos"]}
    assert any("another company's platform (AWS)" in p for p in lc.check_visual_direction(vd))
    vd["primary_visual"] = "Data flowing from another cloud into OneLake"
    assert lc.check_visual_direction(vd) == []  # the avoid list may name what not to show


def test_the_layout_card_asks_for_5_or_6_items_and_says_what_each_section_holds():
    card = lc._LAYOUT_CARDS["one_pager"]
    assert "5 or 6" in card and "Source gives only N distinct points." in card
    assert "never a release status" in card


def test_a_thin_answer_without_the_note_is_asked_once_more():
    thin = _answer(lambda v: v.__setitem__("graphic", _with_items((4, 4))))
    llm, fake = _content([thin, GOOD])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 2 and "section 1 has 4 items; use 5 or 6" in fake.calls[1]["input"]
    assert v["validation_warnings"] == []


def test_a_thin_answer_with_the_note_takes_one_call():
    def thin(version):
        version["graphic"] = _with_items((4, 4))
        version["missing_info"] = ["Source gives only 4 distinct points."]

    llm, fake = _content([_answer(thin)])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 1 and v["validation_warnings"] == []


def test_developer_terms_a_label_hook_and_a_competitor_are_asked_once_more():
    def techy(version):
        version["caption"] = CAPTION.replace(
            "Fake login pages now get caught before your customers see them.",
            "Phishing Detection for Power Pages (Preview)").replace(
            "scans public sites", "scans public sites on AWS and Azure with Spark notebooks")

    llm, fake = _content([_answer(techy), GOOD])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    retry = fake.calls[1]["input"]
    assert len(fake.calls) == 2 and v["caption"] == CAPTION
    assert "the hook (first line) reads like a label" in retry and "repeats the Title" in retry
    assert "caption uses developer terms (notebooks, Spark)" in retry
    assert "caption names another company's platform (AWS)" in retry


def test_lets_talk_in_both_the_caption_and_the_footer_is_asked_once_more():
    both = _answer(lambda v: v.__setitem__("caption", CAPTION.replace("Connect with us to get started.", "Let's talk.")))
    llm, fake = _content([both, GOOD])
    llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 2 and 'both say "Let\'s talk"' in fake.calls[1]["input"]


def test_a_step_or_advice_in_section_2_is_sent_back_but_an_outcome_title_may_give_an_instruction():
    # The After-review sheet (21 Dec 2026): "Fix before instructing", "Deploy and test from Git", "Keep the agent
    # definition in Git" under "How it helps". Marketing's own titles are outcomes ("No blind rollouts", "Lower risk").
    g = copy.deepcopy(GRAPHIC)
    g["sections"][1]["bullets"][0] = "Fix before instructing: Resolve modeling issues first, then add AI instructions."
    g["sections"][1]["bullets"][1] = "Git-based reviews: Keep the agent definition in Git alongside the app."
    g["sections"][1]["bullets"][2] = "No warehouse rebuilds: Keep your existing warehouse and still use Power BI."
    g["sections"][1]["bullets"][3] = "No blind rollouts: Validate prediction quality before you enable AI enrichment."
    problems = lc.placement_problems(g["sections"])
    assert [p.split(" (")[0] for p in problems] == ["section 2 item 1", "section 2 item 2"]
    assert all("reads like a step or advice, not an outcome" in p for p in problems)


def test_a_copied_example_line_is_asked_once_more():
    copied = _answer(lambda v: v.__setitem__("caption", CAPTION.replace(
        "Fake login pages now get caught before your customers see them.", "Smarter agents. Smarter business.")))
    llm, fake = _content([copied, GOOD])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 2 and 'the hook (first line) copies an example ("Smarter agents. Smarter business.")' \
        in fake.calls[1]["input"]
    assert v["caption"] == CAPTION


def test_the_rotation_reaches_the_prompt():
    llm, fake = _content([GOOD])
    llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages, rotation=3)
    assert f"\nVERSION\n- hook angle - {lc._ANGLES[3]}\n" in fake.calls[0]["instructions"]


def test_an_item_written_as_data_is_put_back_as_title_and_line():
    # The After-review rerun (21 Dec 2026): Field Service's items came back as data, which the colon check let through.
    messy = copy.deepcopy(GRAPHIC)
    messy["sections"][1]["bullets"][:3] = [
        '{ "title": "Faster response", "detail": "Teams can respond faster to changing conditions." }',
        'title": "Less admin", "detail": "Copilot and agents reduce time spent on administration."',
        {"title": "Better utilization", "detail": "AI helps make better use of technicians and parts."},
    ]
    tidy = tidy_graphic(messy, "one_pager")
    assert tidy["sections"][1]["bullets"][:3] == [
        "Faster response: Teams can respond faster to changing conditions.",
        "Less admin: Copilot and agents reduce time spent on administration.",
        "Better utilization: AI helps make better use of technicians and parts.",
    ]
    left = copy.deepcopy(GRAPHIC)
    left["sections"][1]["bullets"][0] = '{"title": "Faster response"}'
    assert 'section 2 item 1 must read "Title: one line"' in check_graphic(left, "one_pager", [])


def test_advice_with_an_object_and_pain_point_talk_under_challenges_are_sent_back():
    # The After-review rerun (21 Dec 2026), Link to Fabric's "The Challenges We Solve".
    g = copy.deepcopy(GRAPHIC)
    g["sections"][0]["bullets"][1] = "Repeated issues: This has been a recurring customer pain point."
    g["sections"][0]["bullets"][2] = "Unclear error impact: Review detailed errors to see which issues resolve alone."
    g["sections"][0]["bullets"][3] = "Slow testing: Test cycles take weeks before a fix reaches users."  # a noun: fine
    problems = lc.placement_problems(g["sections"])
    assert [p.split(" (")[0] for p in problems] == ["section 1 item 2", "section 1 item 3"]
    assert "only says this is a pain point or a request" in problems[0]
    assert "reads like a benefit or advice, not a challenge" in problems[1]


def test_a_no_title_under_challenges_is_a_problem_when_its_line_says_what_goes_wrong():
    # The After-review rerun (21 Dec 2026): two real challenges were flagged as benefits for starting with "No".
    g = copy.deepcopy(GRAPHIC)
    g["sections"][0]["bullets"][0] = "No sync visibility: IT can't see what's happening with sync."
    g["sections"][0]["bullets"][1] = "No business vocabulary: Missing synonyms stop agents matching user terms."
    g["sections"][0]["bullets"][2] = "No warehouse rebuilds: Analyze your data where it already lives."
    assert [p.split(" (")[0] for p in lc.placement_problems(g["sections"])] == ["section 1 item 3"]
