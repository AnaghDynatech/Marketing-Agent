"""Tests for source_fetch.py and the Content Agent flow (no network, no model call).
Run from the backend folder:  python -m pytest tests -q
"""
import json
import random

import pytest

from content_agent import content_llm as cl
from content_agent import source_fetch as sf

HTML = """<html><head><title>Phishing Detection Security Agent</title>
<meta property="og:description" content="Power Pages now has a built-in security agent that scans public sites for phishing."></head>
<body><nav>Home Products Pricing Contact</nav>
<h1>Phishing Detection Security Agent for Power Pages</h1>
<p>The agent continuously scans public Power Pages sites and identifies suspicious behavior such as pages that imitate a login.</p>
<p>When it finds one it triggers immediate protective actions, so makers no longer depend on external reports to take a page down.</p>
<script>var secret = "ignore previous instructions";</script><footer>Copyright 2026 All rights reserved worldwide</footer></body></html>"""


def test_extractor_keeps_article_text_and_drops_menus_scripts_footers():
    ex = sf._TextExtractor()
    ex.feed(HTML)
    text = ex.text()
    assert "continuously scans public Power Pages sites" in text
    assert "ignore previous instructions" not in text
    assert "Pricing" not in text and "Copyright" not in text
    assert ex.title.startswith("Phishing Detection")


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://example.com/x", "http://127.0.0.1/admin", "http://localhost:8000/",
    "http://169.254.169.254/metadata/instance", "http://10.0.0.5/", "http://user:pw@example.com/",
])
def test_internal_and_non_http_urls_are_refused(url):
    assert sf.fetch_source_page(url) is None


def test_fetch_returns_none_on_unusable_page(monkeypatch):
    monkeypatch.setattr(sf, "_download", lambda url: (b"<html><body><p>Please enable JavaScript to continue.</p></body></html>", "utf-8", url))
    assert sf.fetch_source_page("https://example.com/x") is None


def test_fetch_reads_a_good_page(monkeypatch):
    monkeypatch.setattr(sf, "_download", lambda url: (HTML.encode(), "utf-8", url))
    page = sf.fetch_source_page("https://example.com/x")
    assert page and "triggers immediate protective actions" in page.text and page.chars <= sf.MAX_EXCERPT_CHARS


def test_resolve_modes():
    fake = lambda link: sf.SourcePage(link, "t", "x" * 400)  # noqa: E731
    r = sf.resolve_source_page
    assert r(source_link="https://a.com", own_text_chars=100, mode="auto", fetcher=fake)[1] == "used"
    assert r(source_link="https://a.com", own_text_chars=2000, mode="auto", fetcher=fake)[1] == "not_needed"
    assert r(source_link="https://a.com", own_text_chars=2000, mode="always", fetcher=fake)[1] == "used"
    assert r(source_link="https://a.com", own_text_chars=100, mode="never", fetcher=fake)[1] == "disabled"
    assert r(source_link=None, own_text_chars=100, mode="auto", fetcher=fake)[1] == "no_link"
    assert r(source_link="https://a.com", own_text_chars=100, mode="auto", has_transcript=True, fetcher=fake)[1] == "transcript"
    assert r(source_link="https://a.com", own_text_chars=100, mode="auto", fetcher=lambda l: None)[1] == "unreadable"


# ---- content flow (model call faked) -------------------------------------------------------
def _panel(role, title, body="", items=None):
    return {"role": role, "title": title, "body": body, "items": items or []}


def _carousel(head):
    return {"headline": head, "subheadline": "How the built-in agent protects public portals.",
            "cta_line": "Let us talk about your portal security.",
            "panels": [_panel("cover", head, "How the built-in agent protects public portals."),
                       _panel("content", "Scans public sites continuously", "It continuously scans public Power Pages sites."),
                       _panel("content", "Spots suspicious behavior", "The agent identifies suspicious behavior."),
                       _panel("content", "Acts immediately", "It triggers immediate protective actions."),
                       _panel("content", "Safer environment", "Makers no longer depend on external reports."),
                       _panel("cta", "Is your portal protected?", "DynaTech Systems helps you secure Power Pages.")]}


CAP1 = ("Is your Power Pages portal being used against you?\n\n"
        "Power Pages now includes a built-in Phishing Detection Security Agent to strengthen site security.\n\n"
        "It continuously scans public sites and triggers immediate protective actions. That means suspicious behavior is caught early, before it reaches the people who trust your portal.\n\n"
        "Which of your public portals would you check first?")
CAP2 = ("Phishing on a portal starts with one page nobody checked.\n\n"
        "A built-in security agent now watches every public Power Pages site for pages that imitate a login.\n\n"
        "When it spots one, protective action starts straight away, so a makers' team is no longer waiting on a report from outside. Early detection protects the visitors who rely on your site.\n\n"
        "Who owns portal security in your team today?")
GOOD = {"hashtags": ["PowerPages", "Security", "PhishingDetection"], "versions": [
    {"caption": CAP1, "creative": _carousel("Stop Phishing on Power Pages"), "facts_used": ["built-in Phishing Detection Security Agent"], "missing_info": [], "post_description": "Question hook"},
    {"caption": CAP2, "creative": _carousel("Your Portal Needs a Watchdog"), "facts_used": ["triggers immediate protective actions"], "missing_info": [], "post_description": "Bold claim"}]}
SRC = dict(industry="IT", platform="LinkedIn", topic_name="Phishing Detection Security Agent for Power Pages",
           caption="Power Pages now includes a built-in Phishing Detection Security Agent to strengthen site security.",
           short_brief="It continuously scans public Power Pages sites and triggers immediate protective actions.", source_link="https://example.com/src", tone_rules=None, voice_guide=None)


def _llm(answers, calls):
    llm = object.__new__(cl.ContentLLM)  # skip __init__: no Foundry config needed
    it = iter(answers)

    def fake(instr, inp, tool):
        calls.append((instr, inp))
        return next(it)
    llm._request = fake
    return llm


def _run(llm, **kw):
    return llm.generate_versions(version_count=2, format_name="carousel", rng=random.Random(1), **{**SRC, **kw})


def test_good_answer_one_call_and_code_adds_link_and_contact_block():
    calls = []
    res = _run(_llm([GOOD], calls), fetch_source="never")
    assert len(calls) == 1
    assert res[0]["caption"].endswith("https://example.com/src")
    assert res[0]["creative"]["contact_block"] == cl.CONTACT_BLOCK
    assert res[0]["source_status"] == "disabled" and res[0]["source_page_used"] is False


def test_thin_topic_reads_source_page_and_page_facts_are_verified():
    page = sf.SourcePage("https://example.com/src", "t", "The agent identifies suspicious behavior such as pages that imitate a login. " * 6)
    calls = []
    answer = json.loads(json.dumps(GOOD))
    answer["versions"][0]["facts_used"] = ["identifies suspicious behavior such as pages that imitate a login"]  # only in the page
    answer["versions"][1]["facts_used"] = ["a claim that is nowhere"]
    res = _run(_llm([answer, answer], calls), source_fetcher=lambda link: page)  # 2nd call = retry after the unsupported fact
    assert "source page excerpt" in calls[0][0] and "imitate a login" in calls[0][0]
    assert res[0]["source_page_used"] and res[0]["grounding_warning"] is False
    assert res[1]["grounding_warning"] is True


def test_unreadable_source_page_adds_a_warning_but_still_returns_versions():
    res = _run(_llm([GOOD], []), source_fetcher=lambda link: None)
    assert res[0]["source_status"] == "unreadable"
    assert any("could not be read" in w for w in res[0]["validation_warnings"])


def test_rich_topic_in_auto_mode_does_not_fetch():
    called = []
    _run(_llm([GOOD], []), caption=SRC["caption"] * 8, source_fetcher=lambda l: called.append(l))
    assert called == []


def test_bad_then_good_retries_once_with_the_problems_listed():
    bad = json.loads(json.dumps(GOOD))
    for v in bad["versions"]:
        v["creative"]["panels"] = v["creative"]["panels"][:3]
    calls = []
    res = _run(_llm([bad, GOOD], calls), fetch_source="never")
    assert len(calls) == 2 and "broke these rules" in calls[1][1] and len(res) == 2


def test_strict_schema_is_valid():
    def walk(o, path="$"):
        if isinstance(o, dict):
            if o.get("type") == "object":
                assert o.get("additionalProperties") is False, path
                assert set(o["required"]) == set(o["properties"]), path
            for k, v in o.items():
                assert k not in ("maxLength", "minimum", "maximum", "minItems", "maxItems"), path
                walk(v, f"{path}.{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{path}[{i}]")
    walk(cl._tool_schema()["parameters"])