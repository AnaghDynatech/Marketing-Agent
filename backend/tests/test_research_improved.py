"""The Research Agent: its topic writer (research_agent/improved.py) and the whole pipeline.

Mocks only: the model, the fetchers and every cache/database function are replaced in memory, and any attempt to
reach the database fails. No database is created or used.
"""
from __future__ import annotations

import contextlib
import dataclasses
import json
import re
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import openai
import pytest

from research_agent import cache, improved, ls_tracing, pipeline, topic_history, web_fill
from research_agent.config import AzureOpenAIConfig, ResearchConfig
from research_agent.llm_client import ResearchLLM
from research_agent.models import Candidate, ResearchRunResult, Source
from scope_judge.scope import EXCLUSIONS

NOW = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)
AZURE = AzureOpenAIConfig("https://fake.example/openai/v1", "fake", "fake-deployment", None, "low")
DOWN = openai.APIConnectionError(request=httpx.Request("POST", "https://fake.example"))  # the model can't be reached
CONFIG = ResearchConfig(topics_per_run=10, candidates_per_source=5, max_candidates_to_llm=60,
                        request_timeout_seconds=15, transcript_excerpt_chars=1500, azure=AZURE)

@pytest.fixture(autouse=True)
def _log_dir(tmp_path):
    """Every test's research runs write their process logs to the test's own folder, never backend/."""
    with patch.object(pipeline, "LOG_DIR", tmp_path / "logs"), patch.object(pipeline, "BACKEND_DIR", tmp_path):
        yield tmp_path / "logs"


FABRIC = Source("blog", "Microsoft Fabric", "https://fabric.example/blog/", "IT", True, 1)
D365 = Source("blog", "Whole D365", "https://d365.example/blog/", "IT", True, 2)
CHANNEL = Source("video", "Microsoft Azure", "https://www.youtube.com/@MicrosoftAzure", "IT", True, 3)


def item(src: Source, slug: str, title: str, hours: int = 1, summary: str = "A summary.") -> Candidate:
    return Candidate(title, f"{src.url}{slug}", "blog", src.category, src.url, NOW - timedelta(hours=hours), summary)


def topic(ids, score, name=None, pillar="Data & BI", primary=None, borderline=False, reason=None, caption=None,
          repeat_of=None, note="Nothing similar in the history.", brief="Why a company audience would care.",
          citations=None):
    """One topic of a fake model answer. Unless `citations` is given, every sentence is cited as the model's own
    wording (an entry with no support), which passes the citation checks."""
    caption = caption or "A caption that fits. It says why."
    if citations is None:
        citations = [{"sentence": s, "support": []} for s in improved.cites.sentences(caption) +
                     improved.cites.sentences(brief)]
    return {"item_ids": ids, "primary_item_id": ids[0] if primary is None and ids else primary,
            "topic_name": name or f"Topic from items {ids}", "caption": caption,
            "short_brief": brief, "score": score, "pillar": pillar,
            "borderline": borderline, "borderline_reason": reason, "repeat_of": repeat_of, "history_note": note,
            "citations": citations}


def response(topics):
    call = SimpleNamespace(type="function_call", name="submit_topics", arguments=json.dumps({"topics": topics}))
    return SimpleNamespace(output=[call])


# ========================================================================================== Marketing rules: items

@pytest.mark.parametrize("text, hit", [
    ("New GPU instances for training", "GPU"), ("Custom chips for AI", "chips"), ("Azure Cobalt 200 VMs", "Cobalt"),
    ("Marketplace private offers", "Marketplace"), ("Changes to the partner programs", "partner programs"),
    ("Procurement made simple", "Procurement"), ("vCPU quotas raised", None), ("Fabric billing update", None),
])
def test_excluded_words_match_whole_words(text, hit):
    found = improved.excluded_area(text)
    assert (found[1] if found else None) == hit


def test_items_about_excluded_areas_never_reach_the_model():
    items = [item(FABRIC, "billing", "Fabric on-demand billing"), item(FABRIC, "cobalt", "Azure Cobalt 200 VMs"),
             item(D365, "pbi", "Power BI report tips")]
    kept, excluded = improved.filter_items(items)
    assert [c.title for c in kept] == ["Fabric on-demand billing", "Power BI report tips"]
    assert [(x["title"], x["reason"]) for x in excluded] == [
        ("Azure Cobalt 200 VMs", "Hardware (CPU, GPU, chips, Azure Cobalt-type topics): 'Cobalt'")]


def test_the_prompt_carries_the_marketing_rules_and_allows_equal_scores():
    text = improved._marketing_rules_text()
    for pillar in improved.PILLARS:
        assert pillar in text
    assert "Never make a topic about: hardware" in text and "corporate news" in text and "borderline=true" in text
    assert "Dynatech does not sell Office or Microsoft 365 services" in text
    assert "may have the same score" in improved.SYSTEM_PROMPT_IMPROVED
    assert "No two items" not in improved.SYSTEM_PROMPT_IMPROVED
    assert improved.TOOL_SCHEMA["parameters"]["properties"]["topics"]["items"]["properties"]["pillar"]["enum"] == list(improved.PILLARS)


# =========================================================================================== checks on the answer

CANDS = [item(FABRIC, "a", "Fabric billing update"), item(D365, "b", "Fabric in Dynamics 365 reports"),
         item(FABRIC, "c", "OneLake shortcuts"), item(D365, "d", "Copilot agents in Finance")]


def test_a_topic_from_several_sources_is_accepted_with_its_main_item_first():
    kept, problems = improved.check_topics([topic([0, 1, 2], 85, primary=1)], CANDS)
    assert problems == [] and kept[0]["item_ids"] == [1, 0, 2]


@pytest.mark.parametrize("bad, message", [
    (topic([0, 9], 80), "is not in the list"),
    (topic([0, 1], 80, primary=3), "primary_item_id must be one of its item_ids"),
    (topic([], 80), "1 to 5 items"),
    (topic([0], 80, pillar="Gaming"), "pillar must be one of"),
    (topic([0], 80, name="GPU clusters for Fabric"), "'GPU' is an excluded area"),
    (topic([0], 80, name=" "), "must not be empty"),
])
def test_a_broken_topic_is_rejected_and_the_rest_kept(bad, message):
    kept, problems = improved.check_topics([bad, topic([3], 70, pillar="AI")], CANDS)
    assert any(message in p for p in problems)
    assert [k["item_ids"] for k in kept] == [[3]]


def test_an_item_claimed_by_two_topics_stays_with_the_higher_score():
    kept, problems = improved.check_topics([topic([0, 1], 60, name="Lower"), topic([1, 2], 90, name="Higher")], CANDS)
    assert [k["topic_name"] for k in kept] == ["Higher"] and any("already used by 'Higher'" in p for p in problems)


def _rank(*answers):
    with patch("research_agent.llm_client.OpenAI") as client:
        create = client.return_value.responses.create
        create.side_effect = [response(a) for a in answers]
        out = improved.rank_topics(ResearchLLM(AZURE), "IT", CANDS, 10)
        return out, create


def test_equal_scores_cause_no_retry_and_both_topics_stay():
    out, create = _rank([topic([0], 80), topic([3], 80, pillar="AI")])
    assert create.call_count == 1 and [t["score"] for t in out] == [80, 80]


def test_a_broken_answer_gets_one_retry_then_only_the_broken_topic_is_dropped():
    answer = [topic([0], 90, pillar="Gaming", name="Bad pillar"), topic([3], 80, pillar="AI")]
    out, create = _rank(answer, answer)
    assert create.call_count == 2 and "pillar must be one of" in create.call_args_list[1].kwargs["input"]
    assert [t["topic_name"] for t in out] == ["Topic from items [3]"]


def test_each_topic_lists_its_sources_main_first_and_the_main_link_is_stored():
    out, create = _rank([topic([0, 1, 2], 85, primary=2, borderline=True, reason="Fabric and Dynamics 365 overlap")])
    t = out[0]
    assert t["source_link"] == CANDS[2].url  # what topics.source_link stores and the Content Agent reads
    assert [(s["title"], s["is_primary"]) for s in t["sources"]] == [
        ("OneLake shortcuts", True), ("Fabric billing update", False), ("Fabric in Dynamics 365 reports", False)]
    assert t["pillar"] == "Data & BI" and t["needs_review"] is True and t["review_reason"] == "Fabric and Dynamics 365 overlap"
    sent = create.call_args.kwargs
    assert "Marketing rules" in sent["instructions"] and sent["tools"][0] is improved.TOOL_SCHEMA


def test_top_n_keeps_equal_scores_and_prefers_more_sources():
    ranked = [{"score": 80, "_support": 1, "_order": 0, "n": "a"}, {"score": 80, "_support": 2, "_order": 1, "n": "b"},
              {"score": 90, "_support": 1, "_order": 2, "n": "c"}, {"score": 70, "_support": 1, "_order": 3, "n": "d"}]
    assert [t["n"] for t in improved.select_top(ranked, 10)] == ["c", "b", "a", "d"]
    assert [t["n"] for t in improved.select_top(ranked, 3)] == ["c", "b", "a"]  # exactly N, ties at the top kept


# ======================================================= runs of the earlier, removed version stay in the same tables

def test_every_run_is_marked_in_its_stored_warnings_and_the_mark_is_hidden_again():
    run = ResearchRunResult(industry="IT", ist_date="2026-12-08", status="ok", warnings=["x"])
    stored = cache.stored_warnings(run)
    assert stored == ["x", cache.IMPROVED_RUN_MARKER]
    assert cache.is_marked(stored) and cache.visible_warnings(stored) == ["x"]
    assert not cache.is_marked(["x"]) and cache.visible_warnings(None) == []  # a run of the earlier, removed version


def test_todays_cache_and_the_last_good_run_never_return_a_run_of_the_earlier_version():
    from sqlalchemy.dialects import postgresql

    sql = str(cache._made_by_this_version().compile(dialect=postgresql.dialect(),
                                                    compile_kwargs={"literal_binds": True}))
    assert cache.IMPROVED_RUN_MARKER in sql and "NOT" not in sql.upper()


# ============================================================================================ the whole run (mocks)

def _no_db(*_a, **_k):
    raise AssertionError("no database in these tests")


def judge_response(input_text: str, out_titles=(), judge_pillar="Data & BI"):
    """The scope judge's answer: every topic in scope (pillar `judge_pillar`) unless its title is in out_titles."""
    verdicts = []
    for i, title in re.findall(r"\[id: (\d+)\]\ntitle: (.*)", input_text):
        out = title in out_titles
        verdicts.append({"id": int(i), "in_scope": not out, "pillar": "none" if out else judge_pillar,
                         "products": [] if out else ["Fabric"], "excluded_area": EXCLUSIONS[3] if out else "none",
                         "reason": "A press release." if out else "About Fabric."})
    call = SimpleNamespace(type="function_call", name="submit_verdicts", arguments=json.dumps({"verdicts": verdicts}))
    return SimpleNamespace(output=[call])


def web_search_response(urls, text="..."):
    """The hosted web_search tool's answer: a message whose URL citations are the pages it found."""
    notes = [SimpleNamespace(type="url_citation", url=u, title=f"Search title {i}") for i, u in enumerate(urls)]
    message = SimpleNamespace(type="message", content=[SimpleNamespace(type="output_text", text=text, annotations=notes)])
    return SimpleNamespace(output=[SimpleNamespace(type="web_search_call"), message])


def _run(answers, sources, items_by_source, judge_out=(), judge_down=False, web=None, config=CONFIG,
         used_before=frozenset(), web_down=False, history=(), web_misses=0):
    """One whole run with mocks. `web`: {url: the page read from it (a Candidate), or None if unreadable}, the
    links the web search returns, in order (none by default). `web_down`: the web search can't be reached.
    `web_misses`: how many of the first search answers cite no page at all.
    `history`: the topics already made that the model is shown (topic_history.saved_entry dicts, newest first, as
    cache.recent_topic_history returns them)."""
    web = web or {}
    calls = SimpleNamespace(fetched=[], web_searches=[], saved=None, instructions=[], inputs=[], judged=[],
                            pages_read=[])

    def blog(source, limit, timeout):
        calls.fetched.append(source.url)
        return list(items_by_source.get(source.url, []))

    def read_page(url, title_hint=""):
        calls.pages_read.append(url)
        return web.get(url)

    def create(**kwargs):
        tools = kwargs.get("tools") or []
        if tools and tools[0].get("type") == "web_search":
            calls.web_searches.append(kwargs)
            if web_down:
                raise DOWN
            if len(calls.web_searches) <= web_misses:
                return web_search_response([], text="No new pages found.")
            return web_search_response(list(web))
        if tools and tools[0].get("name") == "submit_verdicts":
            if judge_down:
                raise DOWN
            calls.judged.append(re.findall(r"title: (.*)", kwargs["input"]))
            return judge_response(kwargs["input"], judge_out)
        calls.instructions.append(kwargs["instructions"])
        calls.inputs.append(kwargs["input"])
        return response(answers.pop(0))

    @contextlib.contextmanager
    def lock(*_a):
        yield True

    with contextlib.ExitStack() as st:
        st.enter_context(patch.object(cache, "get_session", _no_db))
        st.enter_context(patch.object(cache, "ist_today", lambda: "2026-12-08"))
        st.enter_context(patch.object(cache, "load_cached_run", lambda *a, **k: None))
        st.enter_context(patch.object(cache, "find_last_good_run", lambda *a, **k: None))
        st.enter_context(patch.object(cache, "get_previously_used_topic_links", lambda industry: set(used_before)))
        st.enter_context(patch.object(cache, "recent_topic_history", lambda industry, days: list(history)))
        st.enter_context(patch.object(cache, "log_fetched_items", lambda *a: None))
        st.enter_context(patch.object(cache, "save_run", lambda config, result: setattr(calls, "saved", result)))
        st.enter_context(patch.object(pipeline, "engine", SimpleNamespace(connect=_no_db)))
        st.enter_context(patch.object(pipeline, "_run_lock", lock))
        st.enter_context(patch.object(pipeline, "_now", lambda: NOW))  # the age rule counts back from NOW
        st.enter_context(patch.object(pipeline, "load_sources", lambda c, i: list(sources)))
        st.enter_context(patch.object(pipeline, "fetch_blog_candidates", blog))
        st.enter_context(patch.object(web_fill, "read_page", read_page))  # no page is ever downloaded
        st.enter_context(patch.object(pipeline.file_output, "save_output", lambda result: None))
        st.enter_context(patch.object(pipeline.notifier, "notify", lambda *a, **k: None))
        client = st.enter_context(patch("research_agent.llm_client.OpenAI"))
        client.return_value.responses.create.side_effect = create
        result = pipeline.run_research(config, "IT", refresh=True)
    return result, calls


EBOOK = Source("ebook", "LinkedIn eBooks", "https://www.linkedin.com/showcase/x", "IT", False, 4)
ITEMS = {FABRIC.url: [item(FABRIC, "a", "Fabric billing update", 1), item(FABRIC, "x", "Azure Cobalt 200 VMs", 2)],
         D365.url: [item(D365, "b", "Fabric in Dynamics 365 reports", 3)],
         CHANNEL.url: [Candidate("Fabric billing explained", "https://www.youtube.com/watch?v=abc", "video",
                                 CHANNEL.category, CHANNEL.url, NOW, "A walkthrough.")]}


def test_topics_come_from_the_blog_sources_never_youtube_or_ebooks():
    result, calls = _run([[topic([0], 80)]], [FABRIC, CHANNEL, EBOOK, D365], ITEMS)
    assert sorted(calls.fetched) == sorted([FABRIC.url, D365.url])  # the YouTube and eBook sources are not read
    assert "youtube" not in calls.inputs[0].lower() and "video" not in calls.inputs[0]
    assert all(s.source_type == "blog" for s in result.skipped_sources)  # no notice about the other sources
    # 1 topic of 10: the web search looks for the other 9; here it finds nothing, so the run says so.
    assert len(calls.web_searches) == 2 and result.used_web_search is False  # it cited no page, so it is asked twice
    assert len(result.topics) == 1 and result.status == "partial"
    assert result.warnings == ["The blog sources gave 1 good topic(s), 9 short of 10; the web search found none to add."]
    assert result.topics[0].source_type == "blog"


def test_a_run_with_no_blog_source_fails_with_a_plain_reason():
    result, calls = _run([], [CHANNEL, EBOOK], ITEMS)
    assert result.status == "failed" and calls.web_searches == []
    assert result.warnings == ["No blog sources set up for industry 'IT' yet. Topics are made from the blog sources "
                               "(YouTube and eBook sources are not used)."]


def test_a_run_applies_the_rules_and_returns_sources():
    # items newest first: 0 = Fabric billing, 1 = Fabric in D365 (the Cobalt article is left out before the model)
    answer = [topic([0, 1], 80, primary=0)]
    result, calls = _run([answer], [FABRIC, D365], ITEMS)
    assert [x["title"] for x in result.excluded_items] == ["Azure Cobalt 200 VMs"]
    t = result.topics[0]
    assert t.source_link == f"{FABRIC.url}a" and t.pillar == "Data & BI"
    assert [s["url"] for s in t.sources] == [f"{FABRIC.url}a", f"{D365.url}b"]
    assert "Marketing rules" in calls.instructions[0] and "blog articles" in calls.instructions[0]
    assert "type: blog | source: Microsoft Fabric" in calls.inputs[0]


def test_the_scope_judge_checks_every_topic_and_drops_the_ones_outside_the_scope():
    answer = [topic([0], 90, name="Microsoft earnings call"), topic([1], 80, name="Fabric in Dynamics 365 reports")]
    result, calls = _run([answer], [FABRIC, D365], ITEMS, judge_out={"Microsoft earnings call"})
    # A few spare topics are asked for, so the ones the judge drops can be replaced: 10 + 3.
    assert f"the {10 + improved.JUDGE_SPARE_TOPICS} best" in calls.instructions[0]
    assert calls.judged == [["Microsoft earnings call", "Fabric in Dynamics 365 reports"]]  # one call for all topics
    assert [t.topic_name for t in result.topics] == ["Fabric in Dynamics 365 reports"]
    assert result.topics[0].rank == 1
    assert result.judged_out == [{"title": "Microsoft earnings call", "url": f"{FABRIC.url}a",
                                  "reason": f"{EXCLUSIONS[3]}: A press release."}]
    assert calls.saved.judged_out == result.judged_out


def test_the_judge_reads_each_topic_with_its_source_articles():
    from scope_judge import judge as scope_judge

    seen = []
    real = scope_judge.judge

    def spy(llm, items, kind):
        seen.extend(items)
        return real(llm, items, kind)

    with patch.object(scope_judge, "judge", spy):
        _run([[topic([0, 1], 85, name="Fabric billing")]], [FABRIC, D365], ITEMS)
    (item,) = seen
    assert item.title == "Fabric billing"
    assert item.fields == [("caption", "A caption that fits. It says why."), ("brief", "Why a company audience would care."),
                           ("source article", "Fabric billing update. A summary."),
                           ("source article", "Fabric in Dynamics 365 reports. A summary.")]


def test_when_the_judge_is_down_or_finds_nothing_in_scope_the_run_fails_with_a_plain_reason():
    answer = [topic([0], 90, name="Microsoft earnings call")]
    result, _ = _run([answer], [FABRIC, D365], ITEMS, judge_down=True)
    assert result.status == "failed" and result.warnings[0].startswith("The scope judge failed:")
    result, calls = _run([list(answer)], [FABRIC, D365], ITEMS, judge_out={"Microsoft earnings call"})
    assert len(calls.web_searches) == 2  # the web search looked for all 10 (twice), and found none either
    assert result.status == "failed" and result.warnings == [
        "The scope judge found no topic inside Dynatech's scope. The web search found none either."]


def test_the_research_agent_has_one_version_only():
    import inspect

    assert "mode" not in inspect.signature(pipeline.run_research).parameters
    assert not hasattr(pipeline.ResearchLLM, "rank_topics")  # the earlier one-article-per-topic writer is gone
    assert not hasattr(ResearchRunResult(industry="IT", ist_date="2026-12-08", status="ok"), "mode")


# ============================== Marketing team's rules: 14-day age limit, web search when short, a link used once

def page(slug, title, days, host="news.example"):
    """A page the web search found, as read by fetchers/web_page.py (days: its age; None: no date on the page)."""
    url = f"https://{host}/{slug}"
    return Candidate(title, url, "web_news", f"Web search: {host}", f"https://{host}/",
                     None if days is None else NOW - timedelta(days=days), "What the page says.")


def test_articles_older_than_14_days_or_without_a_date_never_reach_the_model(_log_dir):
    menu_link = Candidate("Skip to content", f"{FABRIC.url}#main", "blog", FABRIC.category, FABRIC.url, None, "")
    items = {FABRIC.url: [item(FABRIC, "new", "Fabric billing update", 1), item(FABRIC, "edge", "OneLake shortcuts", 14 * 24),
                          item(FABRIC, "old", "Fabric news from last quarter", 16 * 24), menu_link]}
    result, calls = _run([[topic([0], 80)]], [FABRIC], items, config=dataclasses.replace(CONFIG, topics_per_run=1))
    assert re.findall(r"title: (.*)", calls.inputs[0]) == ["Fabric billing update", "OneLake shortcuts"]  # 14 days: in
    text = _log_text(result, _log_dir)
    assert "1 article with no publish date left out (their age can't be checked): 'Skip to content'." in text
    assert "1 article older than 14 days left out (published before 2026-11-24)." in text
    assert "2 articles are from the last 14 days." in text


def test_when_every_article_is_too_old_the_web_search_looks_for_all_the_topics():
    items = {FABRIC.url: [item(FABRIC, "old", "Fabric news from last quarter", 40 * 24)]}
    fresh = page("fresh", "Fabric data agents now generally available", 2)
    result, calls = _run([[topic([0], 75, name="Fabric data agents")]], [FABRIC], items, web={fresh.url: fresh})
    assert len(calls.inputs) == 1 and "Fabric news from last quarter" not in calls.inputs[0]  # only the web page
    assert [t.source_link for t in result.topics] == [fresh.url] and result.used_web_search is True
    assert result.warnings == ["The blog sources gave 0 good topic(s); a web search added 1.",
                               "Still 9 short of 10: the web search found no more."]


def test_when_the_blogs_give_too_few_topics_a_web_search_fills_the_rest():
    fresh = page("fresh", "Fabric data agents now generally available", 2)
    used = "https://news.example/used-before"
    web = {fresh.url: fresh,
           "https://news.example/old": page("old", "Fabric news from last quarter", 40),  # read, then left out: too old
           "https://news.example/undated": page("undated", "A page with no date", None),  # left out: no date
           "https://news.example/broken": None,  # can't be read
           f"{FABRIC.url}a": None,  # already read from a blog: never opened again
           used: None}  # already used by a saved topic: never opened again
    answers = [[topic([0], 80, name="Fabric billing")], [topic([0], 80, name="Fabric data agents")]]
    result, calls = _run(answers, [FABRIC, D365], ITEMS, web=web, used_before={used})

    (search,) = calls.web_searches
    assert search["tools"] == [{"type": "web_search"}] and search["tool_choice"] == "required"
    # the article age limit, in whole IST days
    assert "published in the last 14 days, on or after 2026-11-24" in search["instructions"]
    assert "  - Fabric billing" in search["instructions"]  # it is told which topics the run already has
    assert "Dynatech" in search["instructions"] and "marketplace" in search["instructions"].lower()  # scope, exclusions
    assert sorted(calls.pages_read) == sorted([fresh.url, "https://news.example/old", "https://news.example/undated",
                                               "https://news.example/broken"])
    assert re.findall(r"title: (.*)", calls.inputs[1]) == [fresh.title]  # only the readable, recent page
    assert calls.judged == [["Fabric billing"], ["Fabric data agents"]]  # web topics meet the scope judge too

    assert [t.topic_name for t in result.topics] == ["Fabric billing", "Fabric data agents"]  # equal: blog first
    assert [t.rank for t in result.topics] == [1, 2]
    web_topic = result.topics[1]
    assert web_topic.source_type == "web_news" and web_topic.source_link == fresh.url
    assert web_topic.sources == [{"source": "Web search: news.example", "title": fresh.title, "url": fresh.url,
                                  "published": "2026-12-06", "is_primary": True}]
    assert result.used_web_search is True and result.status == "partial"
    assert result.warnings == ["The blog sources gave 1 good topic(s); a web search added 1.",
                               "Still 8 short of 10: the web search found no more."]
    assert calls.saved.topics[1].source_link == fresh.url


def test_when_the_search_cites_no_pages_it_is_asked_once_more(_log_dir):
    fresh = page("fresh", "Fabric data agents now generally available", 2)
    answers = [[topic([0], 80, name="Fabric billing")], [topic([0], 80, name="Fabric data agents")]]
    result, calls = _run(answers, [FABRIC, D365], ITEMS, web={fresh.url: fresh}, web_misses=1)
    first, second = calls.web_searches
    assert web_fill.RETRY_NOTE not in first["input"] and second["input"] == first["input"] + web_fill.RETRY_NOTE
    assert second["instructions"] == first["instructions"] and second["tool_choice"] == "required"
    assert [t.topic_name for t in result.topics] == ["Fabric billing", "Fabric data agents"]
    assert result.used_web_search is True and result.topics[1].source_link == fresh.url
    text = _log_text(result, _log_dir)
    assert "it ran 1 web search." in text
    assert "Its answer cited no pages, so there are no links to use. What it wrote:\n      No new pages found." in text
    assert "Asking the search once more" in text and "It returned 1 link (0 already read" in text


def test_the_text_of_a_search_answer_is_read_for_the_log():
    long_text = "word " * 1000
    response = web_search_response([], text=long_text)
    assert web_fill._answer_text(response) == long_text.strip()
    empty = SimpleNamespace(output=[SimpleNamespace(type="web_search_call")])
    assert web_fill._answer_text(empty) == ""


@pytest.mark.parametrize("case", ["enough", "switched off", "down"])
def test_no_web_topics_when_the_blogs_give_enough_or_the_search_is_off_or_down(case, _log_dir):
    config = {"enough": dataclasses.replace(CONFIG, topics_per_run=1),
              "switched off": dataclasses.replace(CONFIG, web_fill=False)}.get(case, CONFIG)
    result, calls = _run([[topic([0], 80)]], [FABRIC, D365], ITEMS, config=config, web_down=case == "down")
    assert len(calls.web_searches) == (1 if case == "down" else 0)
    assert len(result.topics) == 1 and result.topics[0].source_type == "blog" and result.used_web_search is False
    text = _log_text(result, _log_dir)
    if case == "enough":
        assert result.status == "ok" and result.warnings == []
        assert "STEP 5  Web search: not needed, the blogs gave 1 topic." in text
    elif case == "switched off":
        assert result.warnings == ["The blog sources gave 1 good topic(s), 9 short of 10."]
        assert "STEP 5  Web search: switched off (RESEARCH_WEB_FILL), so the run stays 9 short." in text
        assert "(switched off now: RESEARCH_WEB_FILL)" in text
    else:  # the run keeps its blog topics and says the search added none
        assert result.status == "partial"
        assert result.warnings == ["The blog sources gave 1 good topic(s), 9 short of 10; the web search found none to add."]
        assert "The web search failed: all deployments failed" in text


def test_an_article_used_before_never_becomes_a_topic_again():
    result, calls = _run([[topic([0], 80)]], [FABRIC, D365], ITEMS, used_before={f"{FABRIC.url}a"})
    assert "Fabric billing update" not in calls.inputs[0] and "Fabric in Dynamics 365 reports" in calls.inputs[0]


def test_supporting_articles_of_saved_topics_count_as_used_too():
    session = _FakeSession(query_rows={"Industry": [SimpleNamespace(id=1)],
                                       "Topic": [(78, "https://fabric.example/blog/a"), (79, None)]})

    @contextlib.contextmanager
    def get_session():
        yield session

    details = {78: {"sources": [{"url": "https://fabric.example/blog/a"}, {"url": "https://d365.example/blog/b"}]},
               79: {"sources": [{"url": "https://news.example/x"}, "not a source"]}}
    with patch.object(cache, "get_session", get_session), \
            patch.object(cache, "stored_topic_details", lambda s, ids: {i: details[i] for i in ids}):
        links = cache.get_previously_used_topic_links("IT")
    assert links == {"https://fabric.example/blog/a", "https://d365.example/blog/b", "https://news.example/x"}


def test_the_newest_article_of_a_topic_becomes_its_main_article():
    older = item(FABRIC, "preview", "Fabric billing preview", hours=72)
    newer = item(D365, "ga", "Fabric billing now generally available", hours=2)
    with patch("research_agent.llm_client.OpenAI") as client:
        client.return_value.responses.create.side_effect = [response([topic([0, 1], 85, primary=0)])]
        (t,) = improved.rank_topics(ResearchLLM(AZURE), "IT", [older, newer], 10)
    assert t["source_link"] == newer.url  # the model named the older one, but the newest is the main article
    assert [(s["title"], s["is_primary"]) for s in t["sources"]] == [(newer.title, True), (older.title, False)]


def test_the_improved_prompt_groups_by_announcement_and_names_web_pages():
    prompt = improved.SYSTEM_PROMPT_IMPROVED
    assert "same announcement, release or event" in prompt and "primary_item_id is the newest item" in prompt
    assert "never leave out a good, recent announcement only for variety" in prompt
    block = improved.items_block([page("x", "Fabric data agents", 2), item(FABRIC, "a", "Fabric billing update")])
    assert "type: web_news | source: Web search: news.example |" in block
    assert "type: blog | source: Microsoft Fabric (fabric.example) |" in block


# ================================================================== reading a page the web search found

def test_a_web_page_is_read_for_its_own_title_summary_and_date():
    from research_agent.fetchers import web_page

    html = """<html><head><title>Fallback title</title>
      <meta property="og:title" content="Fabric data agents   now GA">
      <meta name="description" content="Data agents in Microsoft Fabric are generally available.">
      <meta property="article:published_time" content="2026-12-06T09:30:00Z">
    </head><body>...</body></html>"""
    c = web_page.page_candidate(html, "https://www.news.example/fabric-agents", "Hint")
    assert (c.title, c.source_type, c.source_category, c.origin_url) == (
        "Fabric data agents now GA", "web_news", "Web search: news.example", "https://news.example/")
    assert c.summary == "Data agents in Microsoft Fabric are generally available."
    assert c.published_at == datetime(2026, 12, 6, 9, 30, tzinfo=timezone.utc)


@pytest.mark.parametrize("head, expected", [
    ('<script type="application/ld+json">{"@graph": [{"@type": "NewsArticle", "datePublished": "2026-12-01"}]}</script>',
     datetime(2026, 12, 1, tzinfo=timezone.utc)),
    ('<meta name="publish-date" content="2026-11-30T10:00:00+05:30">',
     datetime(2026, 11, 30, 10, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))),
    ('<time itemprop="datePublished" datetime="2026-12-02">2 Dec</time>', datetime(2026, 12, 2, tzinfo=timezone.utc)),
    # Tech Community writes datePublished US style
    ('<script type="application/ld+json">{"@type": "BlogPosting", "datePublished": "11/17/2026, 6:15:00 PM"}</script>',
     datetime(2026, 11, 17, 18, 15, tzinfo=timezone.utc)),
    ('<meta name="ms.date" content="2026-11-17T00:00:00Z">', datetime(2026, 11, 17, tzinfo=timezone.utc)),  # Learn
    ('<meta name="date" content="December 8, 2026">', datetime(2026, 12, 8, tzinfo=timezone.utc)),
    ('<meta name="date" content="05/12/2026">', None),  # 5 December or 12 May? Not trusted: no date
    ('<meta property="article:modified_time" content="2026-12-08T10:00:00Z">', None),  # edited is not published
    ("", None),
])
def test_a_web_page_date_comes_only_from_the_page_itself(head, expected):
    from research_agent.fetchers import web_page

    c = web_page.page_candidate(f"<html><head>{head}</head><body></body></html>", "https://news.example/x", "Hint")
    assert c.published_at == expected
    assert c.title == "Hint"  # no title on the page: the search's own title


def test_an_unreadable_web_page_is_skipped_and_never_breaks_the_run():
    from content_agent import llm_client as content_llm
    from research_agent.fetchers import web_page

    with patch.object(content_llm, "_download", lambda url, timeout=None: None):  # refused (private, not HTML, ...)
        assert web_page.read_page("https://10.0.0.1/x") is None

    def broken(url, timeout=None):
        raise RuntimeError("connection reset")

    with patch.object(content_llm, "_download", broken):
        assert web_page.read_page("https://news.example/x") is None

    html = b'<html><head><meta property="article:published_time" content="2026-12-06"></head></html>'
    with patch.object(content_llm, "_download", lambda url, timeout=None: (html, "utf-8", "https://news.example/final")):
        c = web_page.read_page("https://news.example/x", "Hint")
    assert c.url == "https://news.example/final" and c.published_at == datetime(2026, 12, 6, tzinfo=timezone.utc)


def test_a_web_page_gets_a_longer_wait_and_twice_encoded_text_is_decoded():
    from content_agent import llm_client as content_llm
    from research_agent.fetchers import web_page

    waits = []
    html = (b'<html><head><meta property="article:published_time" content="2026-12-10">'
            b'<meta name="description" content="Connectors now power Work IQ.&amp;nbsp;"></head></html>')

    def download(url, timeout=None):
        waits.append(timeout)
        return html, "utf-8", url

    with patch.object(content_llm, "_download", download):
        c = web_page.read_page("https://techcommunity.example/x", "Hint")
    assert waits == [web_page.PAGE_TIMEOUT_SECONDS] == [25]  # Tech Community pages take 5 to 15 s to start
    assert c.summary == "Connectors now power Work IQ."  # the "&nbsp;" left by double encoding is decoded


def test_the_content_agent_download_keeps_its_own_10_second_wait():
    from content_agent import llm_client as content_llm

    waits = []

    class Opener:
        def open(self, req, timeout):
            waits.append(timeout)
            raise OSError("offline")  # stop after the first request

    with patch.object(content_llm, "_url_allowed", lambda url: True), \
            patch.object(content_llm.urllib.request, "build_opener", lambda *a: Opener()):
        assert content_llm._download("https://news.example/x") is None
        assert content_llm._download("https://news.example/x", timeout=25) is None
    assert waits == [10, 25]


@pytest.mark.parametrize("url, expected", [
    ("https://learn.microsoft.com/en-us/python/api/overview/azure/ml", "learn.microsoft.com pages are documentation"),
    ("https://docs.microsoft.com/azure/x", "docs.microsoft.com pages are documentation"),
    ("https://community.fabric.microsoft.com/blog/x/5423020", "community.fabric.microsoft.com refuses automated readers"),
    ("https://techcommunity.microsoft.com/blog/x/4578134", None),
    ("https://azure.microsoft.com/en-us/blog/x/", None),
    ("https://notlearn.microsoft.com/x", None),  # only the site itself and its subdomains
    ("https://learn.microsoft.com.news.example/x", None),
])
def test_documentation_sites_and_a_site_that_refuses_readers_are_never_used(url, expected):
    reason = web_fill.skip_reason(url)
    assert reason is None if expected is None else reason.startswith(expected)


def test_the_web_search_is_told_to_avoid_documentation_and_the_skipped_sites():
    prompt = web_fill.search_prompt("IT", 5, [], 14, date(2026, 11, 27))
    assert "not documentation, reference, SDK, training or release-notes pages" in prompt
    assert "never used: learn.microsoft.com, docs.microsoft.com, community.fabric.microsoft.com;" in prompt
    assert "Tech Community, Learn," not in prompt  # Learn is no longer suggested as a source


def test_skipped_sites_are_never_downloaded_and_a_redirect_to_one_is_dropped(_log_dir):
    fresh = page("fresh", "Sentinel connector builder agent now generally available", 2)
    learn = "https://learn.microsoft.com/en-us/python/api/overview/azure/ml"
    fabric = "https://community.fabric.microsoft.com/blog/x/5423020"
    web = {learn: page("ml", "SDK reference", 1, host="learn.microsoft.com"),
           fabric: page("x", "Fabric feature summary", 2, host="community.fabric.microsoft.com"),
           "https://news.example/moved": page("moved", "Moved to the docs", 2, host="learn.microsoft.com"),
           fresh.url: fresh}
    answers = [[topic([0], 80, name="Fabric billing")], [topic([0], 80, name="Sentinel connector builder")]]
    result, calls = _run(answers, [FABRIC, D365], ITEMS, web=web)
    assert sorted(calls.pages_read) == [fresh.url, "https://news.example/moved"]  # skipped sites are never opened
    assert re.findall(r"title: (.*)", calls.inputs[1]) == [fresh.title]  # the page that led to Learn is dropped
    text = _log_text(result, _log_dir)
    assert f"SKIP  {learn}: learn.microsoft.com pages are documentation, not news" in text
    assert f"SKIP  {fabric}: community.fabric.microsoft.com refuses automated readers" in text
    assert ("SKIP  https://news.example/moved: led to https://learn.microsoft.com/moved, learn.microsoft.com pages "
            "are documentation") in text


# ===================================================================================== the run's process log

def _project(log_dir):
    """The test's stand-in for the project folder (the folder above the patched BACKEND_DIR)."""
    return log_dir.parent.parent


def _log_text(result, log_dir) -> str:
    (path,) = list(log_dir.glob("research_*.log"))
    # relative to the project folder, as the page shows it (backend/research_agent_logs/... in real use)
    assert result.log_file == path.relative_to(_project(log_dir)).as_posix()
    return path.read_text(encoding="utf-8")


def test_a_run_writes_every_step_to_its_own_process_log(_log_dir):
    answer = [topic([0], 90, name="Microsoft earnings call"), topic([1], 80, name="Fabric in Dynamics 365 reports")]
    result, _ = _run([answer], [FABRIC, D365, EBOOK], ITEMS, judge_out={"Microsoft earnings call"})
    assert result.log_file.endswith("_IT.log")
    text = _log_text(result, _log_dir)
    for expected in [
        "=== Research Agent run: industry IT, 10 topics asked for, today's cache ignored",
        "STEP 1  Read 2 blog sources, up to 5 newest articles each",
        "read  Microsoft Fabric (https://fabric.example/blog/): 2 articles, newest 2026-12-08",
        "read  Whole D365 (https://d365.example/blog/): 1 article",
        "only articles from the last 14 days count; when the blogs give too few topics, a web search looks for the rest",
        "no topic repeats one made for IT in the last 30 days; then the scope judge checks every topic; equal scores "
        "are kept.",
        "3 articles fetched",
        "3 different articles (0 repeats removed).",
        "3 articles are from the last 14 days.",
        "None of them was used for a topic before.",
        "Marketing rules, title check (free, before the model): 1 left out.",
        "OUT  Azure Cobalt 200 VMs (Microsoft Fabric): Hardware",
        "2 articles go to the model.",
        "STEP 3  Topics: one model call writes up to 13 topics (10 + 3 spare",
        "Instructions to the model (the same for every call of this run; shown once)",
        "Marketing rules (from Dynatech's Marketing team)",
        "Topics already made: the model sees 0 topics made for IT in the last 30 days (0 added by hand) and must not "
        "make any of them again.",
        "Topics already made (rule: never make the same topic twice)",
        "Input to the model:",
        "<history> Topics already made for this industry in the last 30 days",
        "title: Fabric billing update",
        "Model call 1",
        "Its raw answer (the submit_topics call, 2 topics)",
        "The answer passed the code checks: 2 usable topics.",
        "Topics already made: 2 new topics, 0 repeats left out.",
        "STEP 4  Scope judge: one model call checks all 2 topics",
        "Judge input: 2 LinkedIn topics (each built from articles)",
        "#0 OUT        Microsoft earnings call",
        "1 in scope, 1 left out",
        "STEP 5  Web search: the blogs gave 1 topic, 9 short of 10.",
        "Search instructions to the model:",
        "It returned 0 links (0 already read from a blog or used by a topic).",
        "No usable page was found; the run keeps the blog topics.",
        "STEP 6  Final topics: the top 10 by score (equal scores are all kept; on equal scores blog topics come "
        "first, then more sources)",
        "#1  score 80 | Data & BI | Fabric in Dynamics 365 reports",
        "main 2026-12-08 | Whole D365 | Fabric in Dynamics 365 reports | https://d365.example/blog/b",
        "Saved to the database (research_runs and topics).",
        "=== Result: partial, 1 topic (fresh).",
        "The blog sources gave 1 good topic(s), 9 short of 10; the web search found none to add.",
    ]:
        assert expected in text, expected


def test_a_run_logs_a_broken_answer_and_its_retry(_log_dir):
    bad = [topic([0], 80, name="A", pillar="Gaming"), topic([1], 70, name="B")]  # a pillar Dynatech doesn't have
    good = [topic([0], 80, name="A"), topic([1], 70, name="B")]
    result, _ = _run([bad, good], [FABRIC, D365], ITEMS)
    text = _log_text(result, _log_dir)
    for expected in [
        "Model call 1",
        "The answer broke 1 rule(s); 1 topics are usable:",
        "pillar must be one of",
        "Asking once more with these listed.",
        "Model call 2 (retry, with the broken rules listed at the end of the input)",
        "The answer passed the code checks: 2 usable topics.",
        "STEP 5  Web search: the blogs gave 2 topics, 8 short of 10.",
        "STEP 6  Final topics: the top 10 by score",
        "#1  score 80 | Data & BI | A",
        "#2  score 70 | Data & BI | B",
    ]:
        assert expected in text, expected
    assert text.count("Instructions to the model") == 1  # long texts are shown once per run


def test_a_cached_result_and_a_failed_run_are_logged_too(_log_dir):
    cached = ResearchRunResult(industry="IT", ist_date="2026-12-08", status="ok", from_cache=True,
                               generated_at_utc="2026-12-08T04:30:00+00:00")
    with patch.object(cache, "load_cached_run", lambda *a, **k: cached):
        result = pipeline.run_research(CONFIG, "IT")
    assert result is cached and result.log_file
    text = (_project(_log_dir) / result.log_file).read_text(encoding="utf-8")
    assert "Today's saved run is returned: made 2026-12-08 04:30 UTC, 0 topics, status ok." in text
    assert "=== Result: ok, 0 topics (from the cache)." in text

    failed, _ = _run([], [CHANNEL, EBOOK], ITEMS)
    text = (_project(_log_dir) / failed.log_file).read_text(encoding="utf-8")
    assert "FAILED: No blog sources set up for industry 'IT' yet." in text
    assert "There is no earlier good run to show; the failed run is saved." in text


# ================================================================== where a topic came from (Topics page popup)

class _FakeSession:
    """Just enough of a database session for these tests; nothing is stored anywhere."""

    def __init__(self, rows_by_model=None, query_rows=None):
        self.added: list = []
        self._next_id = 100
        self.rows_by_model = rows_by_model or {}
        self.query_rows = query_rows or {}

    def add(self, row):
        self.added.append(row)

    def flush(self):
        for row in self.added:
            if getattr(row, "id", None) is None:
                self._next_id += 1
                row.id = self._next_id

    def get(self, model, key):
        return self.rows_by_model.get((model.__name__, key))

    def query(self, *entities):
        name = getattr(entities[0], "__name__", None) or getattr(entities[0], "class_", type(entities[0])).__name__
        rows = self.query_rows.get(name, [])

        class Q:
            def filter_by(self, **_):
                return self

            def filter(self, *_):
                return self

            def order_by(self, *_):
                return self

            def one_or_none(self):
                return rows[0] if rows else None

            def all(self):
                return rows

        return Q()


def _improved_result(sources="several"):
    """A saved run with one topic built from several articles, from one, or with none recorded."""
    several = sources == "several"
    t = SimpleNamespace(rank=1, topic_name="Fabric billing", caption="c", short_brief="b", source_type="blog",
                        source_link="https://fabric.example/blog/a", score=90, pillar="Data & BI", needs_review=False,
                        review_reason=None,
                        sources=[{"source": "Microsoft Fabric", "title": "Fabric billing", "url": "https://fabric.example/blog/a",
                                  "published": "2026-12-07", "is_primary": True},
                                 {"source": "Whole D365", "title": "Fabric in Dynamics 365 reports", "url": "https://d365.example/blog/b",
                                  "published": None, "is_primary": False}] if several else [],
                        citations=[{"part": "caption", "sentence": "c", "status": "sourced",
                                    "support": [{"url": "https://d365.example/blog/b", "quote": "Fabric in Dynamics 365"}]}]
                        if several else [])
    if sources == "one":
        t.sources = [{"source": "Microsoft Fabric", "title": "Fabric billing", "url": "https://fabric.example/blog/a",
                      "published": None, "is_primary": True}]
    return ResearchRunResult(industry="IT", ist_date="2026-12-08", status="ok", topics=[t])


@pytest.mark.parametrize("sources, records", [("several", 1), ("none", 0), ("one", 1)])
def test_every_topic_with_sources_gets_its_record_in_audit_log_when_saved(sources, records):
    from app.db.models import AuditLog, Topic as TopicRow

    session = _FakeSession(query_rows={"Industry": [SimpleNamespace(id=1)]})

    @contextlib.contextmanager
    def get_session():
        yield session

    result = _improved_result(sources)
    with patch.object(cache, "get_session", get_session):
        cache.save_run(CONFIG, result)
    audits = [r for r in session.added if isinstance(r, AuditLog)]
    topics = [r for r in session.added if isinstance(r, TopicRow)]
    assert len(topics) == 1 and topics[0].source_link == "https://fabric.example/blog/a"
    assert len(audits) == records
    if records:
        a = audits[0]
        assert (a.action, a.entity_type, a.entity_id) == ("topic_sources", "topic", str(topics[0].id))
        expected = ["https://fabric.example/blog/a"] + (["https://d365.example/blog/b"] if sources == "several" else [])
        assert [s["url"] for s in a.details["sources"]] == expected
        assert set(a.details) == {"sources", "citations", "pillar", "needs_review", "review_reason"}  # no major/minor
        assert a.details["citations"] == result.topics[0].citations  # which line is taken from where, kept too


def test_sources_of_early_runs_are_read_from_the_run_output_file():
    saved = {"topics": [{"topic_name": "Fabric billing", "source_link": "https://fabric.example/blog/a",
                         "sources": [{"source": "Microsoft Fabric", "title": "Fabric billing", "url": "https://fabric.example/blog/a",
                                      "published": None, "is_primary": True}], "pillar": "Data & BI",
                         "needs_review": False, "review_reason": None}]}
    run = SimpleNamespace(ist_date=datetime(2026, 12, 8).date(), topics_per_run=5)
    rows = [SimpleNamespace(id=78, topic_name="Fabric billing", source_link="https://fabric.example/blog/a"),
            SimpleNamespace(id=79, topic_name="Something else", source_link="https://x.example/z")]
    with patch.object(cache.file_output, "read_early_output", lambda industry, day, n: saved if (day, n) == ("2026-12-08", 5) else None):
        details = cache.details_from_output_file(run, "IT", rows)
    assert list(details) == [78] and details[78]["sources"][0]["is_primary"] is True  # only the matching topic


def _call_sources_endpoint(topic, run=None, item=None, source=None, details=None):
    from app.routers import topics as topics_router

    session = _FakeSession(
        rows_by_model={("Topic", topic.id): topic, ("ResearchRun", getattr(run, "id", None)): run,
                       ("Source", getattr(source, "id", None)): source, ("Industry", 1): SimpleNamespace(name="IT")},
        query_rows={"SourceItem": [item] if item else []},
    )

    @contextlib.contextmanager
    def get_session():
        yield session

    with patch.object(topics_router, "get_session", get_session), \
            patch.object(topics_router, "stored_topic_details", lambda s, ids: {ids[0]: details} if details else {}), \
            patch.object(topics_router, "topic_details_for_run", lambda s, r, i: {}):
        return topics_router.get_topic_sources(topic.id)


def test_the_popup_lists_every_source_of_a_topic():
    topic = SimpleNamespace(id=78, research_run_id=13, source_type="video", source_link="https://www.youtube.com/watch?v=abc")
    run = SimpleNamespace(id=13, industry_id=1, warnings=[cache.IMPROVED_RUN_MARKER])
    details = _improved_result().topics[0].__dict__ | {}
    body = _call_sources_endpoint(topic, run, details={"sources": details["sources"]})
    assert len(body["sources"]) == 2 and body["sources"][0]["is_primary"]


def test_the_popup_shows_the_one_source_of_a_topic_of_the_earlier_version_with_its_title():
    topic = SimpleNamespace(id=50, research_run_id=11, source_type="blog", source_link="https://fabric.example/blog/a")
    run = SimpleNamespace(id=11, industry_id=1, warnings=[])
    item = SimpleNamespace(title="Fabric on-demand billing", source_id=16, published_at=datetime(2026, 12, 5, tzinfo=timezone.utc))
    source = SimpleNamespace(id=16, category="Microsoft Fabric")
    body = _call_sources_endpoint(topic, run, item, source)
    assert body == {"topic_id": 50, "sources": [
        {"source": "Microsoft Fabric", "title": "Fabric on-demand billing", "url": "https://fabric.example/blog/a",
         "published": "2026-12-05", "is_primary": True}], "citations": []}


def test_the_popup_names_web_and_hand_typed_sources_and_handles_no_link():
    web = SimpleNamespace(id=60, research_run_id=11, source_type="web_news", source_link="https://news.example/x")
    run = SimpleNamespace(id=11, industry_id=1, warnings=[])
    assert _call_sources_endpoint(web, run)["sources"][0] | {} == {
        "source": "Web search", "title": "https://news.example/x", "url": "https://news.example/x", "published": None, "is_primary": True}
    own = SimpleNamespace(id=61, research_run_id=None, source_type="own_topic", source_link="")
    assert _call_sources_endpoint(own)["sources"] == []


def test_a_hand_added_topic_with_a_link_records_its_source_when_created():
    from app.auth import CurrentUser
    from app.db.models import AuditLog
    from app.routers import topics as topics_router

    for link, records in (("https://blog.example/my-post", 1), (None, 0)):
        session = _FakeSession(query_rows={"Industry": [SimpleNamespace(id=1)]})

        @contextlib.contextmanager
        def get_session():
            yield session

        payload = topics_router.OwnTopicRequest(industry="IT", topic_name="My topic", caption="c", short_brief="b", source_link=link)
        with patch.object(topics_router, "get_session", get_session):
            topics_router.submit_own_topic(payload, current_user=CurrentUser(1, "a@example.com", "A", "user"))
        audits = [r for r in session.added if isinstance(r, AuditLog)]
        assert len(audits) == records
        if records:
            assert audits[0].details["sources"] == [{"source": "Added by hand", "title": link, "url": link,
                                                     "published": None, "is_primary": True}]


# ================================================================ LangSmith tracing (a fake LangSmith: nothing is sent)

class FakeLangSmith:
    """Stands in for the langsmith package: records every span (name, parent, inputs, outputs, error)."""

    def __init__(self, down=False):
        self.spans: list[dict] = []
        self._open: list[dict] = []
        self.down = down

    def trace(self, name, run_type="chain", *, inputs=None, **kwargs):
        fake = self

        class Span:
            def __enter__(self):
                if fake.down:
                    raise ConnectionError("LangSmith can't be reached")
                rec = {"name": name, "run_type": run_type, "inputs": inputs, "outputs": None, "error": None,
                       "parent": fake._open[-1]["name"] if fake._open else None, "extra": kwargs}
                fake.spans.append(rec)
                fake._open.append(rec)
                return SimpleNamespace(trace_id="trace-1", end=lambda outputs=None: rec.update(outputs=outputs))

            def __exit__(self, exc_type, exc, tb):
                rec = fake._open.pop()
                if exc is not None:
                    rec["error"] = repr(exc)
                return False

        return Span()

    def tracing_context(self, **kwargs):
        return contextlib.nullcontext()

    def wrap(self, client):
        """Like wrap_openai: every model call becomes a span inside the step that makes it."""
        fake = self

        class Responses:
            def create(self, **kwargs):
                if fake.down:  # like wrap_openai: traces go out in the background, a LangSmith outage never raises here
                    return client.responses.create(**kwargs)
                with fake.trace("model call", "llm", inputs={"tools": [t.get("name") or t.get("type")
                                                                       for t in kwargs.get("tools") or []]}):
                    return client.responses.create(**kwargs)

        return SimpleNamespace(responses=Responses())


@pytest.fixture
def langsmith_on(monkeypatch):
    fake = FakeLangSmith()
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "lsv2_tr_fake")
    monkeypatch.setattr(ls_tracing, "_langsmith", lambda: fake)
    monkeypatch.setattr(ls_tracing, "wrap", fake.wrap)
    return fake


def test_a_traced_run_is_one_trace_with_every_step_and_model_call(langsmith_on, _log_dir):
    fresh = page("fresh", "Fabric data agents now generally available", 2)
    config = dataclasses.replace(CONFIG, azure=dataclasses.replace(AZURE, api_key="SECRET-AZURE-KEY-123"))
    answers = [[topic([0], 80, name="Fabric billing")], [topic([0], 80, name="Fabric data agents")]]
    result, _ = _run(answers, [FABRIC, D365], ITEMS, web={fresh.url: fresh}, config=config)

    spans = langsmith_on.spans
    assert [(s["name"], s["parent"]) for s in spans] == [
        ("Research Agent run", None),
        ("Read blog sources", "Research Agent run"),
        ("Choose articles", "Research Agent run"),
        ("Write topics", "Research Agent run"), ("model call", "Write topics"),
        ("Scope judge", "Research Agent run"), ("model call", "Scope judge"),
        ("Web search", "Research Agent run"),
        ("Search the web", "Web search"), ("model call", "Search the web"),
        ("Read web pages", "Web search"),
        ("Write topics (web pages)", "Web search"), ("model call", "Write topics (web pages)"),
        ("Scope judge (web topics)", "Web search"), ("model call", "Scope judge (web topics)"),
    ]
    by_name = {s["name"]: s for s in spans}
    root = by_name["Research Agent run"]
    assert root["inputs"] == {"industry": "IT", "topics_asked": 10, "ignore_todays_cache": True}
    assert root["extra"]["tags"] == ["research-agent"]
    assert root["extra"]["metadata"]["process_log"] == result.log_file
    assert root["outputs"]["status"] == "partial"
    assert [t["topic_name"] for t in root["outputs"]["topics"]] == ["Fabric billing", "Fabric data agents"]
    assert root["outputs"]["topics"][1]["found_by"] == "web search"
    assert by_name["Read blog sources"]["outputs"]["articles_fetched"] == 3
    chosen = by_name["Choose articles"]["outputs"]
    assert (chosen["recent"], chosen["used_before"], len(chosen["to_the_model"])) == (3, 0, 2)
    assert chosen["left_out_by_marketing_rules"][0]["title"] == "Azure Cobalt 200 VMs"
    assert by_name["Read web pages"]["outputs"]["kept"][0]["published"] == "2026-12-06"
    assert by_name["Search the web"]["outputs"]["links"] == [{"title": "Search title 0", "url": fresh.url}]
    assert all(s["error"] is None for s in spans)
    # every input and output is chosen by hand: the configuration (with the Azure key) is never sent
    assert "SECRET-AZURE-KEY-123" not in repr(spans) and "ResearchConfig" not in repr(spans)
    assert ("LangSmith: this run is traced in the project 'Marketing Agent - Research Agent' (trace id trace-1)."
            in _log_text(result, _log_dir))


def test_the_project_name_can_be_set(langsmith_on, monkeypatch):
    assert ls_tracing.project() == "Marketing Agent - Research Agent"
    monkeypatch.setenv("LANGSMITH_PROJECT", "Research tests")
    assert ls_tracing.project() == "Research tests"


def test_with_tracing_off_nothing_is_sent_and_the_client_is_not_wrapped(monkeypatch):
    def no_langsmith():
        raise AssertionError("LangSmith must not be used when tracing is off")

    monkeypatch.setattr(ls_tracing, "_langsmith", no_langsmith)
    monkeypatch.setenv("LANGSMITH_API_KEY", "lsv2_tr_fake")  # a key alone doesn't switch it on (conftest: false)
    client = object()
    assert ls_tracing.wrap(client) is client
    result, _ = _run([[topic([0], 80)]], [FABRIC, D365], ITEMS)
    assert len(result.topics) == 1


def test_when_langsmith_is_down_the_run_still_works(langsmith_on):
    langsmith_on.down = True
    result, _ = _run([[topic([0], 80, name="Fabric billing")]], [FABRIC, D365], ITEMS)
    assert [t.topic_name for t in result.topics] == ["Fabric billing"] and langsmith_on.spans == []


def test_an_error_inside_a_step_is_recorded_and_still_raised(langsmith_on):
    with pytest.raises(ValueError, match="broken"):
        with ls_tracing.run("Research Agent run", inputs={}, metadata={}, tags=[]):
            with ls_tracing.step("Write topics"):
                raise ValueError("broken")
    assert [(s["name"], "broken" in (s["error"] or "")) for s in langsmith_on.spans] == [
        ("Research Agent run", True), ("Write topics", True)]


def test_a_step_outside_a_traced_run_sends_nothing(langsmith_on):
    with ls_tracing.step("Write topics") as span:
        span.end(topics=[])
    assert langsmith_on.spans == []


# ============================================= no major/minor labels: removed on 14 Dec 2026 (branch 7-and-14-days-window)

from research_agent import dates  # noqa: E402


def test_the_age_limit_counts_whole_days_in_india_time():
    assert dates.window_start(date(2026, 12, 11), 14) == datetime(2026, 11, 27, tzinfo=dates.IST)
    # 3 Dec 20:00 UTC is already 4 Dec in India; a date-only value (midnight UTC) stays on its own day
    assert dates.first_published([datetime(2026, 12, 3, 20, 0, tzinfo=timezone.utc),
                                  datetime(2026, 12, 9, tzinfo=timezone.utc), None]) == date(2026, 12, 4)
    assert dates.first_published([None]) is None


def test_an_article_from_the_first_day_of_the_14_day_limit_still_reaches_the_model():
    items = {FABRIC.url: [item(FABRIC, "edge", "OneLake shortcuts", 14 * 24),      # 24 Nov (IST): the first day
                          item(FABRIC, "old", "Fabric news from last quarter", 15 * 24)]}  # 23 Nov: too old
    _, calls = _run([[topic([0], 80)]], [FABRIC], items, config=dataclasses.replace(CONFIG, topics_per_run=1))
    assert re.findall(r"title: (.*)", calls.inputs[0]) == ["OneLake shortcuts"]


def test_there_is_no_major_or_minor_label_anywhere():
    import inspect

    fields = improved.TOOL_SCHEMA["parameters"]["properties"]["topics"]["items"]["properties"]
    assert {"item_ids", "pillar", "repeat_of"} <= set(fields)  # the topic's other fields are still asked for
    assert not {"update_type", "update_reason", "update_unsure"} & set(fields)
    prompt = improved.SYSTEM_PROMPT_IMPROVED + topic_history.RULES
    assert "major" not in prompt.lower() and "minor" not in prompt.lower() and "{update_rules}" not in prompt
    assert not {"update_type", "update_reason"} & {f.name for f in dataclasses.fields(pipeline.Topic)}
    assert "outside_window" not in {f.name for f in dataclasses.fields(ResearchRunResult)}
    assert not {"major_window_days", "minor_window_days", "major_score_boost"} & {
        f.name for f in dataclasses.fields(ResearchConfig)}
    assert CONFIG.max_article_age_days == 14 and "_apply_update_windows" not in inspect.getsource(pipeline)


def test_only_a_borderline_topic_asks_for_a_review():
    plain, borderline = topic([0], 80), topic([3], 70, pillar="AI", borderline=True,
                                              reason="Fabric and Dynamics 365 overlap.")
    kept, problems = improved.check_topics([plain, borderline], CANDS)
    assert problems == []
    assert [(k["needs_review"], k["review_reason"]) for k in kept] == [
        (False, None), (True, "Fabric and Dynamics 365 overlap.")]
    assert not {"update_type", "update_reason"} & set(kept[0])


def test_the_model_gets_the_recent_topics_and_the_topic_keeps_its_first_article_day():
    older = item(FABRIC, "preview", "Fabric billing preview", hours=72)  # 5 Dec
    newer = item(D365, "ga", "Fabric billing now generally available", hours=2)  # 8 Dec
    # a topic saved before 14 Dec 2026 may still hold a major/minor label: it is not shown to the model
    history = topic_history.numbered([topic_history.saved_entry(
        "Fabric billing in preview", "A  new\nbilling model.", NOW - timedelta(days=6), "https://fabric.example/blog/p",
        False, {"sources": [{"title": "Fabric billing enters preview", "url": "https://fabric.example/blog/p",
                             "published": "2026-12-01"}], "pillar": "Data & BI", "update_type": "major"})])
    with patch("research_agent.llm_client.OpenAI") as client:
        create = client.return_value.responses.create
        create.side_effect = [response([topic([0, 1], 85, note="H1 covered the preview; this is general availability.")])]
        (t,) = improved.rank_topics(ResearchLLM(AZURE), "IT", [older, newer], 10, history, 30)
    sent = create.call_args.kwargs
    assert "Never make a topic about an announcement a <history> topic already covers" in sent["instructions"]
    assert "<history> Topics already made for this industry in the last 30 days" in sent["input"]
    assert ('H1 | news 2026-12-01 | Data & BI | Fabric billing in preview | articles: '
            '"Fabric billing enters preview"') in sent["input"]
    assert "major" not in sent["input"] and "major" not in sent["instructions"].lower()
    assert (t["_repeat_of"], t["_history_note"]) == (None, "H1 covered the preview; this is general availability.")
    assert t["_first_published"] == date(2026, 12, 5)  # the earliest article: when the news came out
    assert not {"_first_published", "_repeat_of", "_history_note", "update_type"} & set(improved.public_fields(t))


def test_a_9_day_old_announcement_is_kept_and_no_topic_gets_a_score_boost():
    items = {FABRIC.url: [item(FABRIC, "new", "Fabric data agents", 24),           # 7 Dec
                          item(FABRIC, "old", "Fabric SQL databases", 9 * 24),     # 29 Nov: 9 days old, inside 14
                          item(FABRIC, "small", "Fabric adds 3 connectors", 2)]}
    # the model sees the articles newest first: 0 = connectors, 1 = data agents, 2 = SQL databases
    answer = [topic([1], 80, name="Fabric data agents"), topic([2], 90, name="Fabric SQL databases"),
              topic([0], 82, name="Fabric adds 3 connectors")]
    result, _ = _run([answer], [FABRIC], items, config=dataclasses.replace(CONFIG, topics_per_run=2))
    assert [(t.topic_name, t.score) for t in result.topics] == [
        ("Fabric SQL databases", 90), ("Fabric adds 3 connectors", 82)]  # the model's scores, unchanged


def test_a_saved_topic_with_an_old_major_minor_label_still_loads_without_it():
    row = SimpleNamespace(id=7, rank=1, topic_name="Fabric data agents", caption="c", short_brief="b",
                          source_type="blog", source_link="https://fabric.example/blog/a", score=85)
    run = SimpleNamespace(topics=[row], finished_at=NOW, started_at=NOW, warnings=[cache.IMPROVED_RUN_MARKER],
                          ist_date=date(2026, 12, 8), status="ok", candidate_count=3, skipped_sources=[],
                          used_web_search=False, topics_per_run=1)
    details = {7: {"sources": [], "pillar": "Data & BI", "update_type": "major", "update_reason": "A new capability."}}
    (t,) = cache._row_to_result(run, "IT", details).topics
    assert (t.topic_name, t.pillar) == ("Fabric data agents", "Data & BI")
    assert not {"update_type", "update_reason"} & set(dataclasses.asdict(t))


@pytest.mark.parametrize("stored, shown", [
    ((True, "Major or minor update is unclear: The summary is one line."), (False, None)),  # only the removed rule
    ((True, "Fabric and Dynamics 365 overlap. Major or minor update is unclear: Thin."),
     (True, "Fabric and Dynamics 365 overlap.")),  # borderline too: that part stays
    ((True, "Fabric and Dynamics 365 overlap."), (True, "Fabric and Dynamics 365 overlap.")),
    ((False, None), (False, None)),
])
def test_a_review_flag_set_only_by_the_removed_major_minor_rule_is_dropped(stored, shown):
    row = SimpleNamespace(id=7, rank=1, topic_name="Azure on your terms", caption="c", short_brief="b",
                          source_type="blog", source_link="https://azure.example/blog/a", score=76)
    run = SimpleNamespace(topics=[row], finished_at=NOW, started_at=NOW, warnings=[cache.IMPROVED_RUN_MARKER],
                          ist_date=date(2026, 12, 14), status="partial", candidate_count=5, skipped_sources=[],
                          used_web_search=True, topics_per_run=10)
    details = {7: {"sources": [], "pillar": "AI", "needs_review": stored[0], "review_reason": stored[1]}}
    (t,) = cache._row_to_result(run, "IT", details).topics
    assert (t.needs_review, t.review_reason) == shown


# ============================================================ never the same topic twice (the user's rule)

def _saved(name, made, link="", sources=None, pillar="Data & BI", own=False, brief="A brief.", logged=None):
    """A saved topic as cache.recent_topic_history gives it (`made`: when it was made; `sources`: stored with it)."""
    details = {"sources": sources, "pillar": pillar} if sources is not None else None
    return topic_history.saved_entry(name, brief, made, link, own, details, logged)


def test_a_saved_topic_is_dated_by_its_earliest_article_not_by_the_day_it_was_made():
    e = _saved("Fabric data agents", datetime(2026, 12, 8, 4, 0, tzinfo=timezone.utc), "https://f.example/new", [
        {"title": "Data agents are generally available", "url": "https://f.example/new", "published": "2026-12-07"},
        {"title": "Data agents preview recap", "url": "https://f.example/old", "published": "2026-12-02"}])
    assert (e["news_date"], e["made_on"]) == (date(2026, 12, 2), date(2026, 12, 8))
    assert e["titles"] == ["Data agents are generally available", "Data agents preview recap"]  # main article first


def test_a_topic_saved_before_its_sources_were_stored_takes_the_fetch_logs_date_else_the_day_it_was_made():
    made = datetime(2026, 12, 5, 6, 0, tzinfo=timezone.utc)
    logged = _saved("Old topic", made, "https://f.example/a",
                    logged=("Fabric adds mirroring", datetime(2026, 12, 3, 20, 0, tzinfo=timezone.utc)))
    assert (logged["news_date"], logged["titles"]) == (date(2026, 12, 4), ["Fabric adds mirroring"])  # 4 Dec in India
    bare = _saved("Bare topic", made, "https://f.example/b")
    assert (bare["news_date"], bare["titles"]) == (None, [])
    (e,) = topic_history.numbered([bare])
    assert topic_history.line(e) == "H1 | made 2026-12-05 | Bare topic | brief: A brief."


def test_a_topic_added_by_hand_counts_and_is_listed_with_its_brief():
    link = "https://dynatech.example/webinar"
    own = _saved("Our Copilot Studio webinar", datetime(2026, 12, 6, tzinfo=timezone.utc), link,
                 [{"source": "Added by hand", "title": link, "url": link, "published": None}],  # its link, no title
                 pillar=None, own=True, brief="Join  our\nwebinar on agents.")
    (e,) = topic_history.numbered([own])
    assert topic_history.line(e) == ("H1 | made 2026-12-06 | added by hand | Our Copilot Studio webinar | "
                                     "brief: Join our webinar on agents.")


def test_a_topic_made_twice_is_listed_once_newest_first_and_each_gets_an_id():
    entries = [_saved(name, NOW, link) for name, link in [
        ("Fabric data agents", "https://f.example/a"),
        ("fabric data AGENTS", "https://f.example/b"),     # the same name, made again by a refresh
        ("Data agents in Fabric", "https://f.example/a"),  # the same main article
        ("Power BI Copilot", ""), ("Our webinar", "")]]    # no link: never matched by link
    assert [(e["id"], e["topic_name"]) for e in topic_history.numbered(entries)] == [
        ("H1", "Fabric data agents"), ("H2", "Power BI Copilot"), ("H3", "Our webinar")]
    with patch.object(topic_history, "MAX_HISTORY_TOPICS", 2):
        assert [e["id"] for e in topic_history.numbered(entries)] == ["H1", "H2"]
    assert topic_history.history_block([], 30).splitlines()[1] == "(none)"


def test_repeat_of_must_be_an_id_from_the_history_list():
    answer = [topic([0], 80, repeat_of="H9"), topic([1], 70, repeat_of="h2"), topic([3], 60, pillar="AI", repeat_of="none")]
    kept, problems = improved.check_topics(answer, CANDS, frozenset({"H1", "H2"}))
    assert any("repeat_of 'H9' is not an id in the <history> list" in p for p in problems)
    assert [(k["item_ids"], k["repeat_of"]) for k in kept] == [([1], "H2"), ([3], None)]


def test_a_repeat_is_left_out_with_the_topic_it_repeats():
    history = topic_history.numbered([_saved(
        "Fabric data agents generally available", datetime(2026, 12, 6, 6, 0, tzinfo=timezone.utc),
        "https://f.example/a", [{"title": "GA", "url": "https://f.example/a", "published": "2026-12-05"}])])
    topics = [{"topic_name": "Data agents recap", "source_link": "https://n.example/x", "_repeat_of": "H1",
               "_history_note": "A recap of H1."},
              {"topic_name": "Something new", "source_link": "https://n.example/y", "_repeat_of": None}]
    kept, repeats = topic_history.split_repeats(topics, history)
    assert [t["topic_name"] for t in kept] == ["Something new"]
    assert repeats == [{"title": "Data agents recap", "url": "https://n.example/x",
                        "reason": "Same announcement as 'Fabric data agents generally available' (news from "
                                  "2026-12-05, made on 2026-12-06). A recap of H1."}]


BILLING_GA = _saved("Fabric billing generally available", datetime(2026, 12, 5, 6, 0, tzinfo=timezone.utc),
                    "https://elsewhere.example/ga",
                    [{"title": "Fabric billing is generally available", "url": "https://elsewhere.example/ga",
                      "published": "2026-12-04"}])


def test_a_run_leaves_out_a_repeat_and_the_web_search_never_brings_back_a_topic_already_made(_log_dir):
    fresh = page("fresh", "Fabric data agents now generally available", 2)
    answers = [[topic([0], 90, name="Fabric billing update", repeat_of="H1", note="A recap of H1."),
                topic([1], 80, name="Fabric in Dynamics 365 reports")],
               [topic([0], 75, name="Fabric data agents")]]
    result, calls = _run(answers, [FABRIC, D365], ITEMS, web={fresh.url: fresh}, history=[BILLING_GA],
                         config=dataclasses.replace(CONFIG, topics_per_run=2))
    assert [t.topic_name for t in result.topics] == ["Fabric in Dynamics 365 reports", "Fabric data agents"]
    assert result.repeats == calls.saved.repeats == [{
        "title": "Fabric billing update", "url": f"{FABRIC.url}a",
        "reason": "Same announcement as 'Fabric billing generally available' (news from 2026-12-04, made on "
                  "2026-12-05). A recap of H1."}]
    history_line = ('| news 2026-12-04 | Data & BI | Fabric billing generally available | articles: '
                    '"Fabric billing is generally available"')
    assert f"H1 {history_line}" in calls.inputs[0]
    # The web step: this run's blog topic joins the list (first, as the newest), and the search is told every name.
    assert ('H1 | news 2026-12-08 | this run | Data & BI | Fabric in Dynamics 365 reports | articles: '
            '"Fabric in Dynamics 365 reports"') in calls.inputs[1]
    assert f"H2 {history_line}" in calls.inputs[1]
    assert ("  - Fabric in Dynamics 365 reports\n  - Fabric billing generally available"
            in calls.web_searches[0]["instructions"])
    text = _log_text(result, _log_dir)
    for expected in [
        "Topics already made: the model sees 1 topic made for IT in the last 30 days (0 added by hand)",
        "Topics already made: 1 new topic, 1 repeat left out.",
        "REPEAT Fabric billing update: Same announcement as 'Fabric billing generally available'",
        "NEW    Fabric in Dynamics 365 reports: Nothing similar in the history.",
        "The web topics must not repeat 2 topics: this run's 1 blog topic and 1 earlier topic made for IT in the "
        "last 30 days.",
    ]:
        assert expected in text, expected


def test_a_web_topic_that_repeats_this_runs_blog_topic_is_left_out_too():
    fresh = page("fresh", "Fabric in Dynamics 365 reports, a recap", 2)
    answers = [[topic([1], 80, name="Fabric in Dynamics 365 reports")],
               [topic([0], 75, name="Dynamics 365 reports recap", repeat_of="H1", note="A recap of H1.")]]
    result, _ = _run(answers, [FABRIC, D365], ITEMS, web={fresh.url: fresh},
                     config=dataclasses.replace(CONFIG, topics_per_run=2))
    assert [t.topic_name for t in result.topics] == ["Fabric in Dynamics 365 reports"]
    assert result.repeats == [{"title": "Dynamics 365 reports recap", "url": fresh.url,
                               "reason": "Same announcement as 'Fabric in Dynamics 365 reports' (made in this run). "
                                         "A recap of H1."}]


def test_when_every_topic_repeats_one_already_made_the_run_says_so():
    answer = [topic([0], 90, repeat_of="H1"), topic([1], 80, repeat_of="H1")]
    result, calls = _run([answer], [FABRIC, D365], ITEMS, history=[BILLING_GA])
    assert len(calls.web_searches) == 2 and calls.judged == []  # nothing left for the judge; the web found none
    assert result.status == "failed" and result.warnings == [
        "Every topic the model wrote repeats a topic already made. The web search found none either."]


# ================================================================ citations: which line is taken from where (the user)

from research_agent import citations, file_output  # noqa: E402

CITE_ITEMS = [
    item(FABRIC, "agents", "Fabric data agents are now generally available", 1,
         summary="Data agents in Microsoft Fabric reach general availability – with new “governance” controls."),
    item(D365, "reports", "Fabric in Dynamics 365 reports", 2,
         summary="Dynamics 365 reports can now read OneLake data without copies."),
    item(FABRIC, "other", "OneLake shortcuts", 3, summary="Shortcuts to Amazon S3 are faster."),
]
CAPTION = ("Teams wait too long for answers from their data. Fabric data agents are now generally available with new "
           "governance controls.")
BRIEF = "Dynamics 365 reports can read OneLake data without copies."


def cite(sentence, *support):
    return {"sentence": sentence, "support": [{"item_id": i, "quote": q} for i, q in support]}


def cited_topic(cites_, ids=(0, 1), caption=CAPTION, brief=BRIEF, **kw):
    return topic(list(ids), 85, name="Fabric data agents", caption=caption, brief=brief, citations=cites_, **kw)


GOOD_CITES = [cite("Teams wait too long for answers from their data."),
              cite("Fabric data agents are now generally available with new governance controls.",
                   (0, "Fabric data agents are now generally available"), (0, "with new “governance” controls")),
              cite(BRIEF, (1, "Dynamics 365 reports can now read OneLake data without copies"))]


def test_every_sentence_says_where_it_is_taken_from():
    kept, problems = improved.check_topics([cited_topic(GOOD_CITES)], CITE_ITEMS)
    assert problems == []
    out = citations.for_topic(kept[0]["citations"], {"caption": CAPTION, "short_brief": BRIEF}, CITE_ITEMS)
    assert [(c["part"], c["status"]) for c in out] == [("caption", "own_words"), ("caption", "sourced"),
                                                       ("brief", "sourced")]
    assert out[1]["support"] == [{"url": CITE_ITEMS[0].url, "quote": "Fabric data agents are now generally available"},
                                 {"url": CITE_ITEMS[0].url, "quote": "with new “governance” controls"}]
    assert out[2]["support"] == [{"url": CITE_ITEMS[1].url,
                                  "quote": "Dynamics 365 reports can now read OneLake data without copies"}]


def test_a_quote_matches_whatever_its_case_spaces_quote_marks_and_dashes():
    entries, problems = citations.check([cite("Data agents reach GA.", (0, "IN microsoft  FABRIC reach general "
                                                                          "availability - with new \"governance\""))],
                                        {"caption": "Data agents reach GA.", "short_brief": ""}, [0], CITE_ITEMS, "t")
    assert problems == [] and len(entries[0]["support"]) == 1


@pytest.mark.parametrize("support, message", [
    ((0, "Fabric data agents now ship worldwide"), "is not in the title or summary of item 0; copy the words exactly"),
    ((2, "Shortcuts to Amazon S3 are faster"), "a citation names item 2, which is not one of this topic's item_ids"),
    ((0, "Fabric data"), "must be 3 to 30 words copied from item 0"),
])
def test_a_quote_the_source_does_not_hold_is_never_shown(support, message):
    bad = [GOOD_CITES[0], cite(GOOD_CITES[1]["sentence"], support), GOOD_CITES[2]]
    kept, problems = improved.check_topics([cited_topic(bad)], CITE_ITEMS)
    assert len(kept) == 1 and any(message in p for p in problems)  # the topic stays; the rule goes to the retry
    out = citations.for_topic(kept[0]["citations"], {"caption": CAPTION, "short_brief": BRIEF}, CITE_ITEMS)
    assert out[1] == {"part": "caption", "sentence": GOOD_CITES[1]["sentence"], "status": "unconfirmed", "support": []}


def test_a_sentence_without_an_entry_is_reported_and_shown_as_not_confirmed():
    kept, problems = improved.check_topics([cited_topic(GOOD_CITES[:2])], CITE_ITEMS)
    assert problems == ["'Fabric data agents': citations has no entry for 1 sentence(s), for example "
                        f"{BRIEF!r}; give one entry for every sentence of the caption and short_brief"]
    out = citations.for_topic(kept[0]["citations"], {"caption": CAPTION, "short_brief": BRIEF}, CITE_ITEMS)
    assert out[2]["status"] == "unconfirmed"


def test_broken_citations_get_the_one_retry_listed_after_the_other_broken_rules():
    bad = [GOOD_CITES[0], cite(GOOD_CITES[1]["sentence"], (0, "Fabric data agents now ship worldwide")), GOOD_CITES[2]]
    with patch("research_agent.llm_client.OpenAI") as client:
        create = client.return_value.responses.create
        create.side_effect = [response([cited_topic(bad), topic([2], 70, pillar="Gaming", name="Bad pillar")]),
                              response([cited_topic(GOOD_CITES)])]
        out = improved.rank_topics(ResearchLLM(AZURE), "IT", CITE_ITEMS, 10)
    note = create.call_args_list[1].kwargs["input"].split("broke these rules")[1]
    assert create.call_count == 2 and note.index("pillar must be one of") < note.index("is not in the title or summary")
    assert [c["status"] for c in out[0]["citations"]] == ["own_words", "sourced", "sourced"]


def test_sentences_split_differently_or_cut_by_the_caption_limit_keep_their_citation():
    whole = [cite(CAPTION, (0, "Fabric data agents are now generally available")), GOOD_CITES[2]]  # one entry, 2 sentences
    kept, problems = improved.check_topics([cited_topic(whole)], CITE_ITEMS)
    assert problems == []
    cut = "Teams wait too long for answers from their data. Fabric data agents are now generally available."
    out = citations.for_topic(kept[0]["citations"], {"caption": cut, "short_brief": BRIEF}, CITE_ITEMS)
    assert [c["status"] for c in out] == ["sourced", "sourced", "sourced"]


def test_sentences_are_split_at_full_stops_only():
    assert citations.sentences("Fabric v2.5 ships. It adds e.g. agents! Why? 3 reasons.") == [
        "Fabric v2.5 ships.", "It adds e.g. agents!", "Why?", "3 reasons."]


def test_the_prompt_asks_for_citations_and_the_answer_must_carry_them():
    assert "Citation rules" in improved.SYSTEM_PROMPT_IMPROVED and "copied exactly" in improved.SYSTEM_PROMPT_IMPROVED
    schema = improved.TOOL_SCHEMA["parameters"]["properties"]["topics"]["items"]
    assert "citations" in schema["required"]
    assert schema["properties"]["citations"]["items"]["properties"]["support"]["items"]["required"] == ["item_id", "quote"]


def test_a_run_returns_saves_and_logs_the_citations_of_blog_and_web_topics(_log_dir):
    fresh = page("fresh", "Copilot Studio adds agent memory", 2)
    web_cites = [cite("Copilot Studio adds agent memory.", (0, "Copilot Studio adds agent memory")),
                 cite("Why a company audience would care.")]
    answers = [[cited_topic(GOOD_CITES)],
               [topic([0], 80, name="Copilot Studio memory", pillar="AI", caption="Copilot Studio adds agent memory.",
                      citations=web_cites)]]
    items = {FABRIC.url: [CITE_ITEMS[0], CITE_ITEMS[2]], D365.url: [CITE_ITEMS[1]]}
    result, calls = _run(answers, [FABRIC, D365], items, web={fresh.url: fresh},
                         config=dataclasses.replace(CONFIG, topics_per_run=2))
    blog_topic, web_topic = result.topics
    assert [c["status"] for c in blog_topic.citations] == ["own_words", "sourced", "sourced"]
    assert web_topic.citations[0]["support"] == [{"url": fresh.url, "quote": "Copilot Studio adds agent memory"}]
    assert calls.saved.topics[0].citations == blog_topic.citations
    text = _log_text(result, _log_dir)
    assert '[1] main' in text and 'caption: "Teams wait too long for answers from their data." <- the agent\'s own wording' in text
    assert '[1] "Fabric data agents are now generally available"' in text
    txt = file_output._render_txt(result)
    assert "Which line is taken from where:" in txt and '<- [2] "Dynamics 365 reports can now read OneLake data' in txt


def test_a_topic_saved_before_citations_loads_with_none():
    row = SimpleNamespace(id=7, rank=1, topic_name="Old topic", caption="c", short_brief="b", source_type="blog",
                          source_link="https://fabric.example/blog/a", score=80)
    run = SimpleNamespace(topics=[row], finished_at=NOW, started_at=NOW, ist_date=date(2026, 12, 8), status="ok",
                          candidate_count=3, skipped_sources=[], warnings=[], used_web_search=False, topics_per_run=5)
    result = cache._row_to_result(run, "IT", {7: {"sources": [{"url": row.source_link}], "pillar": "Data & BI"}})
    assert result.topics[0].citations == []


def test_the_topic_popup_returns_the_citations_with_the_sources():
    topic_row = SimpleNamespace(id=78, research_run_id=13, source_type="blog", source_link=f"{FABRIC.url}a")
    run = SimpleNamespace(id=13, industry_id=1, warnings=[cache.IMPROVED_RUN_MARKER])
    stored = {"sources": [{"url": f"{FABRIC.url}a"}], "citations": [{"part": "caption", "sentence": "c",
                                                                      "status": "own_words", "support": []}]}
    body = _call_sources_endpoint(topic_row, run, details=stored)
    assert body["citations"] == stored["citations"]
    assert _call_sources_endpoint(topic_row, run, details={"sources": [{"url": f"{FABRIC.url}a"}]})["citations"] == []
