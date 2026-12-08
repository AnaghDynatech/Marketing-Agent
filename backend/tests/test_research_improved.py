"""The improved Research Agent version (research_agent/improved.py) and the version switch in the pipeline.

Mocks only: the model, the fetchers and every cache/database function are replaced in memory, and any attempt to
reach the database fails. No database is created or used.
"""
from __future__ import annotations

import contextlib
import json
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import openai
import pytest

from research_agent import cache, improved, pipeline
from research_agent.config import AzureOpenAIConfig, ResearchConfig
from research_agent.llm_client import ResearchLLM
from research_agent.models import Candidate, ResearchRunResult, Source
from scope_judge.scope import EXCLUSIONS

NOW = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)
AZURE = AzureOpenAIConfig("https://fake.example/openai/v1", "fake", "fake-deployment", None, "low")
DOWN = openai.APIConnectionError(request=httpx.Request("POST", "https://fake.example"))  # the model can't be reached
CONFIG = ResearchConfig(topics_per_run=10, candidates_per_source=5, max_candidates_to_llm=60,
                        request_timeout_seconds=15, transcript_excerpt_chars=1500, azure=AZURE)

FABRIC = Source("blog", "Microsoft Fabric", "https://fabric.example/blog/", "IT", True, 1)
D365 = Source("blog", "Whole D365", "https://d365.example/blog/", "IT", True, 2)
CHANNEL = Source("video", "Microsoft Azure", "https://www.youtube.com/@MicrosoftAzure", "IT", True, 3)


def item(src: Source, slug: str, title: str, hours: int = 1, summary: str = "A summary.") -> Candidate:
    return Candidate(title, f"{src.url}{slug}", "blog", src.category, src.url, NOW - timedelta(hours=hours), summary)


def topic(ids, score, name=None, pillar="Data & BI", primary=None, borderline=False, reason=None, caption=None):
    return {"item_ids": ids, "primary_item_id": ids[0] if primary is None and ids else primary,
            "topic_name": name or f"Topic from items {ids}", "caption": caption or "A caption that fits. It says why.",
            "short_brief": "Why a company audience would care.", "score": score, "pillar": pillar,
            "borderline": borderline, "borderline_reason": reason}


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


# ================================================================================= same tables, kept per version

def test_an_improved_run_is_marked_in_its_stored_warnings_and_the_mark_is_hidden_again():
    run = ResearchRunResult(industry="IT", ist_date="2026-12-08", status="ok", warnings=["x"], mode="improved")
    stored = cache.stored_warnings(run)
    assert stored == ["x", cache.IMPROVED_RUN_MARKER]
    assert cache.split_marker(stored) == (["x"], "improved")
    classic = ResearchRunResult(industry="IT", ist_date="2026-12-08", status="ok", warnings=["x"])
    assert cache.stored_warnings(classic) == ["x"] and cache.split_marker(["x"]) == (["x"], "classic")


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


def _run(mode, answers, sources, items_by_source, judge_out=(), judge_down=False):
    calls = SimpleNamespace(fetched=[], web_searches=0, saved=None, instructions=[], inputs=[], judged=[])

    def blog(source, limit, timeout):
        calls.fetched.append(source.url)
        return list(items_by_source.get(source.url, []))

    def create(**kwargs):
        tools = kwargs.get("tools") or []
        if tools and tools[0].get("type") == "web_search":
            calls.web_searches += 1
            return SimpleNamespace(output=[])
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
        st.enter_context(patch.object(cache, "get_previously_used_topic_links", lambda industry: set()))
        st.enter_context(patch.object(cache, "log_fetched_items", lambda *a: None))
        st.enter_context(patch.object(cache, "save_run", lambda config, result: setattr(calls, "saved", result)))
        st.enter_context(patch.object(pipeline, "engine", SimpleNamespace(connect=_no_db)))
        st.enter_context(patch.object(pipeline, "_run_lock", lock))
        st.enter_context(patch.object(pipeline, "load_sources", lambda c, i: list(sources)))
        st.enter_context(patch.object(pipeline, "fetch_blog_candidates", blog))
        st.enter_context(patch.object(pipeline.file_output, "save_output", lambda result: None))
        st.enter_context(patch.object(pipeline.notifier, "notify", lambda *a, **k: None))
        client = st.enter_context(patch("research_agent.llm_client.OpenAI"))
        client.return_value.responses.create.side_effect = create
        result = pipeline.run_research(CONFIG, "IT", refresh=True, mode=mode)
    return result, calls


EBOOK = Source("ebook", "LinkedIn eBooks", "https://www.linkedin.com/showcase/x", "IT", False, 4)
ITEMS = {FABRIC.url: [item(FABRIC, "a", "Fabric billing update", 1), item(FABRIC, "x", "Azure Cobalt 200 VMs", 2)],
         D365.url: [item(D365, "b", "Fabric in Dynamics 365 reports", 3)],
         CHANNEL.url: [Candidate("Fabric billing explained", "https://www.youtube.com/watch?v=abc", "video",
                                 CHANNEL.category, CHANNEL.url, NOW, "A walkthrough.")]}


@pytest.mark.parametrize("mode", ["classic", "improved"])
def test_both_versions_make_topics_from_blog_sources_only(mode):
    answer = ([topic([0], 80)] if mode == "improved" else
              [{"item_id": 0, "topic_name": "Topic", "caption": "A caption.", "short_brief": "Brief.", "score": 80}])
    result, calls = _run(mode, [answer], [FABRIC, CHANNEL, EBOOK, D365], ITEMS)
    assert sorted(calls.fetched) == sorted([FABRIC.url, D365.url])  # the YouTube and eBook sources are not read
    assert "youtube" not in calls.inputs[0].lower() and "video" not in calls.inputs[0]
    assert all(s.source_type == "blog" for s in result.skipped_sources)  # no notice about the other sources
    # No web-search fill either: 1 topic of 10 stays 1, and the run says the blogs were short.
    assert calls.web_searches == 0 and result.used_web_search is False
    assert len(result.topics) == 1 and result.status == "partial"
    assert result.warnings == ["The blog sources gave 1 good topic(s), 9 short of 10."]
    assert result.topics[0].source_type == "blog"


def test_a_run_with_no_blog_source_fails_with_a_plain_reason():
    result, _calls = _run("classic", [], [CHANNEL, EBOOK], ITEMS)
    assert result.status == "failed"
    assert result.warnings == ["No blog sources set up for industry 'IT' yet. Topics are made from blog sources only."]


def test_an_improved_run_applies_the_rules_and_returns_sources():
    # items newest first: 0 = Fabric billing, 1 = Fabric in D365 (the Cobalt article is left out before the model)
    answer = [topic([0, 1], 80, primary=0)]
    result, calls = _run("improved", [answer], [FABRIC, D365], ITEMS)
    assert result.mode == "improved" and calls.saved.mode == "improved"
    assert [x["title"] for x in result.excluded_items] == ["Azure Cobalt 200 VMs"]
    t = result.topics[0]
    assert t.source_link == f"{FABRIC.url}a" and t.pillar == "Data & BI"
    assert [s["url"] for s in t.sources] == [f"{FABRIC.url}a", f"{D365.url}b"]
    assert "Marketing rules" in calls.instructions[0] and "blog articles" in calls.instructions[0]
    assert "type: blog | source: Microsoft Fabric" in calls.inputs[0]


def test_the_scope_judge_checks_every_improved_topic_and_drops_the_ones_outside_the_scope():
    answer = [topic([0], 90, name="Microsoft earnings call"), topic([1], 80, name="Fabric in Dynamics 365 reports")]
    result, calls = _run("improved", [answer], [FABRIC, D365], ITEMS, judge_out={"Microsoft earnings call"})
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
        _run("improved", [[topic([0, 1], 85, name="Fabric billing")]], [FABRIC, D365], ITEMS)
    (item,) = seen
    assert item.title == "Fabric billing"
    assert item.fields == [("caption", "A caption that fits. It says why."), ("brief", "Why a company audience would care."),
                           ("source article", "Fabric billing update. A summary."),
                           ("source article", "Fabric in Dynamics 365 reports. A summary.")]


def test_when_the_judge_is_down_or_finds_nothing_in_scope_the_run_fails_with_a_plain_reason():
    answer = [topic([0], 90, name="Microsoft earnings call")]
    result, _ = _run("improved", [answer], [FABRIC, D365], ITEMS, judge_down=True)
    assert result.status == "failed" and result.warnings[0].startswith("The scope judge failed:")
    result, _ = _run("improved", [list(answer)], [FABRIC, D365], ITEMS, judge_out={"Microsoft earnings call"})
    assert result.status == "failed" and result.warnings == ["The scope judge found no topic inside Dynatech's scope."]


def test_the_current_version_keeps_its_own_prompt():
    classic_answer = [{"item_id": 0, "topic_name": "Topic", "caption": "A caption.", "short_brief": "Brief.", "score": 80}]
    result, calls = _run("classic", [classic_answer], [FABRIC, D365], ITEMS)
    assert calls.judged == []  # the scope judge is for the improved version only
    assert result.mode == "classic" and result.excluded_items == [] and result.judged_out == []
    assert "Marketing rules" not in calls.instructions[0]     # the original prompt
    assert "blog articles" in calls.instructions[0] and "transcript" not in calls.instructions[0]
    assert result.topics[0].pillar is None and result.topics[0].needs_review is False
    # its one source is recorded like the improved version's (title, source name, date), to be stored with it
    assert result.topics[0].sources == [{"source": "Microsoft Fabric", "title": "Fabric billing update",
                                         "url": f"{FABRIC.url}a", "published": "2026-12-08", "is_primary": True}]
    assert calls.saved.topics[0].sources == result.topics[0].sources


def test_an_unknown_mode_is_refused():
    with pytest.raises(ValueError, match="classic or improved"):
        pipeline.run_research(CONFIG, "IT", mode="turbo")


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


def _improved_result(mode="improved"):
    t = SimpleNamespace(rank=1, topic_name="Fabric billing", caption="c", short_brief="b", source_type="blog",
                        source_link="https://fabric.example/blog/a", score=90, pillar="Data & BI", needs_review=False,
                        review_reason=None,
                        sources=[{"source": "Microsoft Fabric", "title": "Fabric billing", "url": "https://fabric.example/blog/a",
                                  "published": "2026-12-07", "is_primary": True},
                                 {"source": "Whole D365", "title": "Fabric in Dynamics 365 reports", "url": "https://d365.example/blog/b",
                                  "published": None, "is_primary": False}] if mode == "improved" else [])
    return ResearchRunResult(industry="IT", ist_date="2026-12-08", status="ok", topics=[t], mode=mode)


@pytest.mark.parametrize("mode, records", [("improved", 1), ("classic", 0), ("classic-with-source", 1)])
def test_every_topic_with_sources_gets_its_record_in_audit_log_when_saved(mode, records):
    from app.db.models import AuditLog, Topic as TopicRow

    session = _FakeSession(query_rows={"Industry": [SimpleNamespace(id=1)]})

    @contextlib.contextmanager
    def get_session():
        yield session

    result = _improved_result("classic" if mode.startswith("classic") else mode)
    if mode == "classic-with-source":
        result.topics[0].sources = [{"source": "Microsoft Fabric", "title": "Fabric billing", "url": "https://fabric.example/blog/a",
                                     "published": None, "is_primary": True}]
    with patch.object(cache, "get_session", get_session):
        cache.save_run(CONFIG, result)
    audits = [r for r in session.added if isinstance(r, AuditLog)]
    topics = [r for r in session.added if isinstance(r, TopicRow)]
    assert len(topics) == 1 and topics[0].source_link == "https://fabric.example/blog/a"
    assert len(audits) == records
    if records:
        a = audits[0]
        assert (a.action, a.entity_type, a.entity_id) == ("topic_sources", "topic", str(topics[0].id))
        expected = ["https://fabric.example/blog/a"] + (["https://d365.example/blog/b"] if mode == "improved" else [])
        assert [s["url"] for s in a.details["sources"]] == expected


def test_sources_of_older_improved_runs_are_read_from_the_run_output_file():
    saved = {"topics": [{"topic_name": "Fabric billing", "source_link": "https://fabric.example/blog/a",
                         "sources": [{"source": "Microsoft Fabric", "title": "Fabric billing", "url": "https://fabric.example/blog/a",
                                      "published": None, "is_primary": True}], "pillar": "Data & BI",
                         "needs_review": False, "review_reason": None}]}
    run = SimpleNamespace(ist_date=datetime(2026, 12, 8).date(), topics_per_run=5)
    rows = [SimpleNamespace(id=78, topic_name="Fabric billing", source_link="https://fabric.example/blog/a"),
            SimpleNamespace(id=79, topic_name="Something else", source_link="https://x.example/z")]
    with patch.object(cache.file_output, "read_output", lambda industry, day, n, mode: saved if (day, n, mode) == ("2026-12-08", 5, "improved") else None):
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


def test_the_popup_lists_every_source_of_an_improved_topic():
    topic = SimpleNamespace(id=78, research_run_id=13, source_type="video", source_link="https://www.youtube.com/watch?v=abc")
    run = SimpleNamespace(id=13, industry_id=1, warnings=[cache.IMPROVED_RUN_MARKER])
    details = _improved_result().topics[0].__dict__ | {}
    body = _call_sources_endpoint(topic, run, details={"sources": details["sources"]})
    assert body["research_mode"] == "improved" and len(body["sources"]) == 2 and body["sources"][0]["is_primary"]


def test_the_popup_shows_the_one_source_of_a_current_version_topic_with_its_title():
    topic = SimpleNamespace(id=50, research_run_id=11, source_type="blog", source_link="https://fabric.example/blog/a")
    run = SimpleNamespace(id=11, industry_id=1, warnings=[])
    item = SimpleNamespace(title="Fabric on-demand billing", source_id=16, published_at=datetime(2026, 12, 5, tzinfo=timezone.utc))
    source = SimpleNamespace(id=16, category="Microsoft Fabric")
    body = _call_sources_endpoint(topic, run, item, source)
    assert body == {"topic_id": 50, "research_mode": "classic", "sources": [
        {"source": "Microsoft Fabric", "title": "Fabric on-demand billing", "url": "https://fabric.example/blog/a",
         "published": "2026-12-05", "is_primary": True}]}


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
