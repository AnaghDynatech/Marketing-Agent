"""Citations in the Content and Edit agents (content_agent/citations.py): which line of a post is taken from where.
No network, no database: the model and the page reader are fakes."""
from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest

from content_agent import citations as cites
from content_agent.edit_client import EditLLM
from content_agent.llm_client import ContentLLM, SourcePage, _tool_schema
from research_agent.config import AzureOpenAIConfig

CONFIG = AzureOpenAIConfig(endpoint="https://example.test", api_key="x", deployment="x", fallback_deployment=None,
                           reasoning_effort=None)

URL1 = "https://www.microsoft.com/blog/phishing-agent"
URL2 = "https://techcommunity.example/power-pages-admin"
PAGE1 = ("The agent continuously scans public Power Pages sites and identifies suspicious behavior such as pages that "
         "imitate a login. When it finds one it triggers immediate protective actions, so makers no longer depend on "
         "external reports to take a page down.")
PAGE2 = "Admins can review every detection in the Power Platform admin center and restore a site with one click."
SOURCES = [
    {"source": "Power Pages blog", "title": "Phishing detection agent for Power Pages", "url": URL1,
     "published": "2026-12-12", "is_primary": True, "known": ["identifies suspicious behavior such as pages"]},
    {"source": "Tech Community", "title": "Reviewing detections", "url": URL2, "published": "2026-12-13",
     "is_primary": False},
]
TOPIC = dict(
    industry="IT", platform="LinkedIn", topic_name="Phishing detection agent for Power Pages",
    caption="Power Pages adds a security agent that scans public sites for phishing.",
    short_brief="A built-in security agent finds phishing pages on public Power Pages sites and acts on them.",
    tone_rules=None, voice_guide=None, version_count=1, layout="headline_boxes",
)

S1 = "What if your site spotted fake login pages before customers did?"
S2 = "Power Pages now scans public sites around the clock for pages that imitate a login."
S3 = "When it finds one, it acts at once instead of waiting for an outside report."
S4 = "Admins see every detection in one admin center and can restore a site with a single click."
S5 = "Which of your sites would you protect first?"
CAPTION = f"{S1}\n\n{S2} {S3}\n\n{S4} {S5}"
GRAPHIC = {
    "headline": "Fake login pages get caught before customers see them",
    "subheadline": "",
    "boxes": [{"title": "Always-on scanning", "detail": ""}, {"title": "Instant protective action", "detail": ""},
              {"title": "One-click restore", "detail": ""}],
    "bottom_line": "Your public sites stay trusted without extra work.",
    "slides": [], "sections": [], "details": [], "cta_line": "",
}
CITATIONS = [
    {"text": S1, "support": []},
    {"text": S2, "support": [{"source": 1, "quote": "continuously scans public Power Pages sites"}]},
    {"text": S3, "support": [{"source": 1, "quote": "triggers immediate protective actions"}]},
    {"text": S4, "support": [{"source": 2, "quote": "restore a site with one click"}]},
    {"text": S5, "support": []},
    {"text": GRAPHIC["headline"], "support": [{"source": 1, "quote": "pages that imitate a login"}]},
    {"text": "Always-on scanning", "support": [{"source": 1, "quote": "continuously scans public Power Pages sites"}]},
    {"text": "Instant protective action", "support": [{"source": 1, "quote": "triggers immediate protective actions"}]},
    {"text": "One-click restore", "support": [{"source": 2, "quote": "restore a site with one click"}]},
    {"text": GRAPHIC["bottom_line"], "support": []},
]
GOOD = {
    "layout": "headline_boxes",
    "hashtags": ["PowerPages", "PhishingDetection", "Security"],
    "versions": [{
        "caption": CAPTION,
        "graphic": GRAPHIC,
        "visual_direction": {"eye_catcher_needed": False, "eye_catcher_text": "",
                             "primary_visual": "A Power Pages admin screen listing a flagged phishing page",
                             "avoid": []},
        "citations": CITATIONS,
        "missing_info": [],
        "post_description": "Question hook about fake login pages.",
    }],
}


def _pages(url: str) -> SourcePage | None:
    return {URL1: SourcePage(url=URL1, title="t", text=PAGE1), URL2: SourcePage(url=URL2, title="t", text=PAGE2)}.get(url)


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


def _with_citations(change) -> dict:
    answer = copy.deepcopy(GOOD)
    change(answer["versions"][0]["citations"])
    return answer


def _by_text(citations: list[dict]) -> dict[str, dict]:
    return {c["text"]: c for c in citations}


# ---- the lines of a version -----------------------------------------------------------------------------------------
def test_caption_lines_split_paragraphs_and_sentences_and_drop_the_link():
    stored = f"{CAPTION}\n\n{URL1}"
    body = cites.caption_body(stored)
    assert body == CAPTION
    assert [t for _, _, t in cites.caption_lines(body)] == [S1, S2, S3, S4, S5]


def test_graphic_lines_cover_every_line_in_reading_order_without_the_contact_line():
    g = {"headline": "Cover title here", "subheadline": "A cover line.", "intro": "It starts here. Then it helps.",
         "slides": [{"title": "First point", "body": "It does one thing. It does another."}],
         "sections": [{"title": "Who it is for", "body": "Admins.", "bullets": ["Makers", "Owners"]}],
         "details": ["Date: TBC"], "cta_line": "Let's talk about your portal.", "contact": "sales@example.com"}
    assert cites.graphic_lines(g) == [
        ("graphic", "Headline", "Cover title here"),
        ("graphic", "Subheadline", "A cover line."),
        ("graphic", "Introduction", "It starts here."),
        ("graphic", "Introduction", "Then it helps."),
        ("graphic", "Slide 1 title", "First point"),
        ("graphic", "Slide 1", "It does one thing."),
        ("graphic", "Slide 1", "It does another."),
        ("graphic", "Section 1 title", "Who it is for"),
        ("graphic", "Section 1", "Admins."),
        ("graphic", "Section 1 item 1", "Makers"),
        ("graphic", "Section 1 item 2", "Owners"),
        ("graphic", "Detail", "Date: TBC"),
        ("graphic", "Call to action", "Let's talk about your portal."),
    ]


# ---- reading the sources --------------------------------------------------------------------------------------------
def test_read_sources_reads_every_page_and_keeps_title_and_known_lines_when_a_page_cannot_be_read():
    own = {"source": "Topic added by hand", "title": "My topic", "url": None, "text": "My typed text."}
    read = cites.read_sources([SOURCES[0], SOURCES[1], own], lambda url: None if url == URL1 else _pages(url))
    assert [s.number for s in read] == [1, 2, 3]
    assert (read[0].read, read[0].text) == (False, "Phishing detection agent for Power Pages\n"
                                                   "identifies suspicious behavior such as pages")
    assert (read[1].read, read[1].text) == (True, PAGE2)
    assert (read[2].read, read[2].text) == (True, "My typed text.")
    assert read[2].public() == {"source": "Topic added by hand", "title": "My topic", "url": None, "published": None,
                                "is_primary": False, "read": True}


def test_read_sources_never_fails_and_keeps_at_most_five():
    def broken(url):
        raise RuntimeError("network down")

    many = [{"source": f"S{i}", "title": f"T{i}", "url": f"https://example.com/{i}"} for i in range(7)]
    read = cites.read_sources(many, broken)
    assert len(read) == cites.MAX_SOURCES and not any(s.read for s in read)
    assert [s.read for s in cites.read_sources(SOURCES, None)] == [False, False]  # reading switched off


# ---- checking the model's citations ---------------------------------------------------------------------------------
def _numbered():
    return cites.read_sources(SOURCES, _pages)


def test_check_keeps_quotes_found_and_moves_a_quote_to_the_source_that_holds_it():
    raw = [{"text": S2, "support": [{"source": 2, "quote": "continuously scans public Power Pages sites"}]},
           {"text": S4, "support": [{"source": 2, "quote": "Restore a site with  one click."}]}]
    c = cites.check(raw, cites.caption_lines(f"{S2} {S4}"), _numbered(), "version 1")
    assert c.problems == [] and c.notes == [] and c.not_found == []
    assert [e["support"] for e in c.entries] == [[(1, "continuously scans public Power Pages sites")],
                                                 [(2, "Restore a site with one click.")]]


def test_check_reports_a_quote_found_in_no_source_and_notes_bad_lengths_and_missing_lines():
    raw = [{"text": S2, "support": [{"source": 1, "quote": "scans every website on the internet"}]},
           {"text": S3, "support": [{"source": 1, "quote": "triggers"}]}]
    c = cites.check(raw, cites.caption_lines(f"{S2} {S3} {S4}"), _numbered(), "version 1")
    assert c.not_found == ["scans every website on the internet"]
    assert len(c.problems) == 1 and "is not in source 1" in c.problems[0]
    assert any("must be 3 to 30 words" in n for n in c.notes)
    assert any("no entry for 1 line(s)" in n and S4 in n for n in c.notes)
    assert c.quotes == ["scans every website on the internet", "triggers"]


def test_for_lines_gives_every_line_a_status():
    raw = [{"text": S1, "support": []},
           {"text": S2, "support": [{"source": 1, "quote": "continuously scans public Power Pages sites"}]},
           {"text": S3, "support": [{"source": 1, "quote": "a claim that is nowhere at all"}]}]
    lines = cites.caption_lines(f"{S1} {S2} {S3} {S4}")
    c = cites.check(raw, lines, _numbered(), "version 1")
    out = cites.for_lines(c.entries, lines)
    assert [x["status"] for x in out] == ["own_words", "sourced", "unconfirmed", "unconfirmed"]
    assert out[1]["support"] == [{"source": 1, "quote": "continuously scans public Power Pages sites"}]
    assert out[1]["part"] == "caption" and out[1]["label"] == "Caption"


def test_carry_over_keeps_unchanged_lines_and_marks_changed_ones_as_edited():
    old = [{"part": "caption", "label": "Caption", "text": S2, "status": "sourced",
            "support": [{"source": 1, "quote": "continuously scans public Power Pages sites"}]},
           {"part": "graphic", "label": "Headline", "text": "Old headline", "status": "own_words", "support": []}]
    new = cites.carry_over(old, cites.caption_lines(f"{S2} A line a person wrote.")
                           + [("graphic", "Headline", "Old headline")])
    assert [(x["text"], x["status"]) for x in new] == [
        (S2, "sourced"), ("A line a person wrote.", "edited"), ("Old headline", "own_words")]
    assert new[0]["support"] == old[0]["support"]


# ---- the Content agent ----------------------------------------------------------------------------------------------
def test_generate_versions_returns_citations_and_the_numbered_sources_in_one_call():
    llm, fake = _content([GOOD])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 1
    instructions = fake.calls[0]["instructions"]
    assert "[1] Power Pages blog | 2026-12-12 | Phishing detection agent for Power Pages" in instructions
    assert PAGE2 in instructions and "CITATIONS (which line is taken from where)" in instructions

    assert v["citation_sources"] == [
        {"source": "Power Pages blog", "title": "Phishing detection agent for Power Pages", "url": URL1,
         "published": "2026-12-12", "is_primary": True, "read": True},
        {"source": "Tech Community", "title": "Reviewing detections", "url": URL2, "published": "2026-12-13",
         "is_primary": False, "read": True},
    ]
    by_text = _by_text(v["citations"])
    assert [c["text"] for c in v["citations"]][:5] == [S1, S2, S3, S4, S5]  # caption first, the link left out
    assert by_text[S1]["status"] == "own_words"
    assert by_text[S4]["support"] == [{"source": 2, "quote": "restore a site with one click"}]
    assert by_text["One-click restore"] == {"part": "graphic", "label": "Box 3", "text": "One-click restore",
                                            "status": "sourced",
                                            "support": [{"source": 2, "quote": "restore a site with one click"}]}
    assert v["caption"] == CAPTION  # no source link in the caption (Marketing's guidelines, 21 Dec 2026)
    assert "triggers immediate protective actions" in v["facts_used"]
    assert (v["grounding_warning"], v["unsupported_snippets"], v["source_status"]) == (False, [], "used")


def test_a_quote_found_in_no_source_asks_the_model_once_more():
    bad = _with_citations(lambda c: c[1]["support"].__setitem__(0, {"source": 1, "quote": "cuts phishing by 90 percent"}))
    llm, fake = _content([bad, GOOD])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 2
    assert "'cuts phishing by 90 percent' is not in source 1" in fake.calls[1]["input"]
    assert v["grounding_warning"] is False and _by_text(v["citations"])[S2]["status"] == "sourced"


def test_a_quote_still_not_found_after_the_retry_is_flagged_not_dropped():
    bad = _with_citations(lambda c: c[1]["support"].__setitem__(0, {"source": 1, "quote": "cuts phishing by 90 percent"}))
    llm, fake = _content([bad, bad])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 2
    assert v["grounding_warning"] is True and v["unsupported_snippets"] == ["cuts phishing by 90 percent"]
    assert _by_text(v["citations"])[S2]["status"] == "unconfirmed"


def test_a_missed_line_alone_does_not_cost_a_second_answer():
    missed = _with_citations(lambda c: c.pop())  # no entry for the bottom line
    llm, fake = _content([missed])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 1
    assert _by_text(v["citations"])[GRAPHIC["bottom_line"]]["status"] == "unconfirmed"


def test_an_unreadable_main_page_warns_and_the_post_is_still_made():
    llm, fake = _content([GOOD, GOOD])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=lambda url: _pages(url) if url == URL2 else None)
    assert v["source_status"] == "unreadable" and v["citation_sources"][0]["read"] is False
    assert any("main source's page could not be read" in w for w in v["validation_warnings"])
    assert _by_text(v["citations"])[S4]["status"] == "sourced"  # source 2 was read
    assert v["grounding_warning"] is True  # source 1's quotes could not be checked


def test_reading_switched_off_and_a_topic_without_sources():
    llm, fake = _content([GOOD, GOOD])  # with titles only, the quotes cannot be found: asked once more
    called = []
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, fetch_source="never", source_fetcher=called.append)
    assert called == [] and v["source_status"] == "disabled" and len(fake.calls) == 2

    no_sources = copy.deepcopy(GOOD)
    no_sources["versions"][0]["citations"] = []
    llm, fake = _content([no_sources])
    [v] = llm.generate_versions(**TOPIC, sources=[], source_fetcher=_pages)
    assert "return an empty `citations` list" in fake.calls[0]["instructions"]
    assert (v["citations"], v["citation_sources"], v["source_status"]) == (None, None, "no_link")


def _strict(schema: dict, path: str = "") -> list[str]:
    """Where a schema breaks the strict function-calling rules (every object: all keys required, nothing extra)."""
    wrong = []
    if schema.get("type") == "object":
        if schema.get("additionalProperties") is not False or set(schema.get("required", [])) != set(schema["properties"]):
            wrong.append(path or "root")
        for key, sub in schema["properties"].items():
            wrong += _strict(sub, f"{path}.{key}")
    if schema.get("type") == "array":
        wrong += _strict(schema["items"], f"{path}[]")
    return wrong


@pytest.mark.parametrize("layout", ["auto", "carousel"])
def test_the_schemas_with_citations_are_strict(layout):
    from content_agent.edit_client import _TOOL_SCHEMA

    assert _strict(_tool_schema(layout)["parameters"]) == []
    assert _strict(_TOOL_SCHEMA["parameters"]) == []


# ---- the Edit agent -------------------------------------------------------------------------------------------------
def test_the_edit_agent_cites_the_caption_it_writes():
    edited = f"{S2}\n\n{S4} {S5}"
    answer = {"caption": edited, "hashtags": ["PowerPages"], "image_text": "Fake logins caught",
              "post_description": "Shorter.", "citations": [
                  {"text": S2, "support": [{"source": 1, "quote": "continuously scans public Power Pages sites"}]},
                  {"text": S4, "support": [{"source": 2, "quote": "restore a site with one click"}]},
                  {"text": S5, "support": []}]}
    llm = EditLLM(CONFIG)
    fake = _FakeResponses([answer])
    llm._client = SimpleNamespace(responses=fake)
    out = llm.apply_edit(topic_name=TOPIC["topic_name"], caption=TOPIC["caption"], short_brief=TOPIC["short_brief"],
                         current_caption=f"{CAPTION}\n\n{URL1}", current_hashtags=["PowerPages"],
                         current_image_text="x", change_request="Make it shorter.", source_link=URL1,
                         sources=SOURCES, source_fetcher=_pages)
    assert "[2] Tech Community" in fake.calls[0]["instructions"]
    assert [(c["text"], c["status"]) for c in out["citations"]] == [(S2, "sourced"), (S4, "sourced"), (S5, "own_words")]
    assert out["caption"] == edited  # the old caption's link is taken off and not put back
    assert out["facts_used"] == ["continuously scans public Power Pages sites", "restore a site with one click"]
    assert out["grounding_warning"] is False and len(out["citation_sources"]) == 2
