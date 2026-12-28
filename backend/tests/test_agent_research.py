"""The Research Agent from the chat (agent/tools/research.py): when it starts at once and when it asks first, the
questions, the live steps, Stop, and the card with every topic. The research pipeline itself is a fake here."""
from __future__ import annotations

import contextlib
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from agent_fakes import JOY, MIA, agent_db, messages, new_chat, of_type, text_of, turn, use_model  # noqa: F401

from agent.llm.fake import text_response, tool_response
from agent.runs import RunHandle, run_manager
from agent.tools import registry
from agent.tools import research as research_tool
from agent.tools.registry import ConfirmPreview, ToolContext, execute_tool
from app.db.models import AgentMessage, AgentTraceEvent, AuditLog, Industry, Job, Post, ResearchRun, Source, Topic
from app.routers import research as research_router
from content_agent import usage as usage_log
from research_agent import cache, pipeline, progress
from research_agent.models import ResearchRunResult
from research_agent.models import Topic as FoundTopic

COMMAND = "Run the Research Agent to find new topics."
IT10 = {"industry": "IT", "topic_count": 10}
TODAY = "2026-12-28"


def found(n: int, **change) -> FoundTopic:
    t = FoundTopic(
        rank=n, topic_name=f"Copilot news {n}", caption=f"Caption {n}.", short_brief=f"What news {n} brings.",
        source_type="blog", source_link=f"https://ms.example/{n}", score=100 - n, industry="IT", pillar="Power Platform",
        sources=[{"source": "Power Apps blog", "title": f"News {n}", "url": f"https://ms.example/{n}", "is_primary": True}],
    )
    for k, v in change.items():
        setattr(t, k, v)
    return t


@pytest.fixture
def research(agent_db, monkeypatch):  # noqa: F811
    """A research pipeline that reports its steps, saves its topics and says how it was called."""
    seen = SimpleNamespace(calls=[], result=None, on_step=None, error=None)

    def run(config, industry, refresh=False, topics_per_run=None):
        seen.calls.append({"industry": industry, "refresh": refresh, "count": topics_per_run})
        progress.step("sources", "Reading 9 blog sources")
        if seen.on_step:
            seen.on_step()
        if seen.error:
            raise seen.error
        usage_log.record(SimpleNamespace(model="gpt-research", usage=SimpleNamespace(
            input_tokens=900, output_tokens=100, input_tokens_details=None)), "research")
        progress.step("save", "Saving topics")
        result = seen.result or ResearchRunResult(
            industry=industry, ist_date=TODAY, status="ok", topics=[found(n) for n in range(1, (topics_per_run or 10) + 1)],
            topics_per_run=topics_per_run or 10,
        )
        if result.topics and not result.from_cache:
            cache.save_run(config, result)
        return result

    monkeypatch.setattr(cache, "get_session", agent_db)
    monkeypatch.setattr(cache, "ist_today", lambda: TODAY)
    monkeypatch.setattr(research_router, "get_session", agent_db)
    monkeypatch.setattr(research_router, "run_research", run)
    with agent_db() as s:
        s.add_all([Source(source_type="blog", category="Blog", url=f"https://b{i}.example", industry_id=1) for i in range(9)])
    return seen


def ran_today(get_session, topics: int = 10, status: str = "ok") -> None:
    with get_session() as s:
        run = ResearchRun(industry_id=1, ist_date=date.fromisoformat(TODAY), status=status, topics_per_run=10,
                          warnings=[cache.IMPROVED_RUN_MARKER], finished_at=datetime(2026, 12, 28, 5, 0, tzinfo=timezone.utc))
        s.add(run)
        s.flush()
        s.add_all([Topic(research_run_id=run.id, industry_id=1, rank=n, topic_name=f"Saved {n}", caption="c", short_brief="b",
                         source_type="blog", source_link=f"https://s.example/{n}", score=80) for n in range(1, topics + 1)])


def ctx(chat: int = 7, run=None) -> ToolContext:
    return ToolContext(conversation_id=chat, user_id=JOY.id, user_name=JOY.name, user_role=JOY.role, run=run,
                       tool_use_id="t1", step_key="k1")


def call(args: dict, **kw):
    out = execute_tool(ctx(**kw), {"id": "t1", "name": "run_research", "input": args})
    return out, out.content[0]["text"]


def preview(args: dict, chat: int = 7):
    return registry.confirm_preview(ctx(chat), {"id": "t1", "name": "run_research", "input": args})


# ---------------------------------------------------------------------------
# starting it


def test_the_command_starts_the_run_at_once_and_shows_all_ten_topics(agent_db, research):  # noqa: F811
    model = use_model(tool_response(("run_research", IT10)), text_response("I'd post topic 1 first."))
    chat = new_chat(agent_db, JOY)
    events = turn(chat, JOY, text=COMMAND)

    assert not of_type(events, "confirm")  # the message was the go-ahead
    assert research.calls == [{"industry": "IT", "refresh": False, "count": 10}]
    steps = of_type(events, "progress")
    call_id = of_type(events, "tool_call")[0]["tool_use_id"]
    assert [e["text"] for e in steps] == ["Reading 9 blog sources", "Saving topics"]
    assert {e["tool_use_id"] for e in steps} == {call_id}

    card = of_type(events, "card")[0]["card"]
    assert (card["kind"], card["made"], len(card["topics"])) == ("topics", "new", 10)
    with agent_db() as s:
        saved = {t.id: t.topic_name for t in s.query(Topic)}
    assert {t["topic_id"]: t["name"] for t in card["topics"]} == saved
    first = card["topics"][0]  # everything the topic's popup shows is in the card
    assert first["caption"] == "Caption 1." and first["source_list"][0]["url"] == "https://ms.example/1"
    kept = next(m for m in messages(agent_db, chat) if m.role == "tool")
    assert kept.meta["cards"] == [card]  # there again after a reload
    told = text_of(model.calls[-1]["messages"][-1])
    assert "10 topics found for IT" in told and "don't list them again" in " ".join(told.split())
    assert of_type(events, "run_completed")[0]["status"] == "done"


def test_the_run_is_recorded_for_the_person_and_its_model_calls_are_counted(agent_db, research):  # noqa: F811
    use_model(tool_response(("run_research", IT10)), text_response("Done."))
    turn(new_chat(agent_db, JOY), JOY, text=COMMAND)
    with agent_db() as s:
        row = s.query(AuditLog).filter_by(action="research_run").one()
        assert row.user_id == JOY.id and row.details["via"] == "assistant"
        assert s.query(Job).one().status == "succeeded"
        used = s.query(AgentTraceEvent).filter_by(type="tool_llm").one()
        assert (used.name, used.input_tokens, used.data["purpose"]) == ("gpt-research", 900, "research")


@pytest.mark.parametrize("text, direct", [
    (COMMAND, True),
    ("please start research agent", True),
    ("run the Research Agent for 5 topics", True),
    ("What does the Research Agent do?", False),
    ("Don't run the Research Agent", False),
    ("Any good topics this week?", False),
])
def test_only_a_message_that_asks_for_the_run_skips_the_card(agent_db, research, text, direct):  # noqa: F811
    chat = new_chat(agent_db, JOY)
    with agent_db() as s:
        s.add(AgentMessage(conversation_id=chat, role="user", content=[{"type": "text", "text": text}], status="complete"))
    card = preview(IT10, chat)
    if direct:
        assert card is None
    else:
        assert isinstance(card, ConfirmPreview)
        assert "up to 10 new topics for IT" in card.lines[0] and "9 blog sources" in card.lines[1]


def test_one_message_starts_one_run_and_a_second_asks(agent_db, research):  # noqa: F811
    use_model(tool_response(("run_research", IT10)), tool_response(("run_research", {**IT10, "if_run_today": "again"})))
    events = turn(new_chat(agent_db, JOY), JOY, text=COMMAND)
    assert len(research.calls) == 1
    assert of_type(events, "confirm")[0]["confirm"]["warnings"]
    assert of_type(events, "run_completed")[0]["status"] == "waiting_user"


def test_a_run_the_assistant_proposes_waits_for_go_ahead(agent_db, research):  # noqa: F811
    use_model(tool_response(("run_research", {**IT10, "topic_count": 5})), text_response("Here they are."))
    chat = new_chat(agent_db, JOY)
    events = turn(chat, JOY, text="I need something new to post about")
    assert of_type(events, "confirm") and not research.calls
    events = turn(chat, JOY, approved=True)
    assert research.calls[0]["count"] == 5
    assert len(of_type(events, "card")[0]["card"]["topics"]) == 5
    assert of_type(events, "progress")


# ---------------------------------------------------------------------------
# what is asked first


def test_todays_research_is_not_made_twice_without_asking(agent_db, research):  # noqa: F811
    ran_today(agent_db)
    ask = {"questions": [{"question": "Show today's topics or research again?", "header": "Research", "options": [
        {"label": "Show today's", "description": "At once"}, {"label": "Research again", "description": "A few minutes"}]}]}
    use_model(tool_response(("run_research", {})), tool_response(("ask_user", ask)),
              tool_response(("run_research", {**IT10, "if_run_today": "again"})), text_response("Done."))
    chat = new_chat(agent_db, JOY)
    events = turn(chat, JOY, text=COMMAND)
    assert not research.calls and of_type(events, "questions")
    assert of_type(events, "tool_result")[0]["ok"]  # a question, not a failure
    events = turn(chat, JOY, answers={"Show today's topics or research again?": "Research again"})
    assert not of_type(events, "confirm")  # they asked for it, and have just answered
    assert research.calls == [{"industry": "IT", "refresh": True, "count": 10}]


def test_todays_topics_can_be_shown_without_a_run(agent_db, research):  # noqa: F811
    ran_today(agent_db, topics=8)
    with agent_db() as s:
        first = s.query(Topic).filter_by(rank=1).one().id
        s.add(Post(owner_id=JOY.id, industry_id=1, topic_id=first, status="Drafting"))
    assert preview({"if_run_today": "show"}) is None
    out, text = call({"if_run_today": "show"})
    card = out.cards[0]
    assert not research.calls and card["made"] == "today" and len(card["topics"]) == 8
    assert [t["post_id"] for t in card["topics"]][:2] == [1, None]
    assert "already has post 1" in text


def test_a_failed_or_empty_run_today_is_not_in_the_way(agent_db, research):  # noqa: F811
    ran_today(agent_db, topics=0, status="failed")
    assert isinstance(preview(IT10), ConfirmPreview)


def test_everything_the_person_did_not_say_is_asked_in_one_go(agent_db, research):  # noqa: F811
    text = preview({}).content[0]["text"]
    assert "all in ONE call" in text and "1. Which industry" in text and "“IT” (9 blog sources)" in text
    assert "Another industry" in text and "2. How many new topics?" in text and "Today's research" not in text
    assert "Which industry" not in (left := preview({"industry": "IT"}).content[0]["text"]) and "How many" in left
    assert "How many" not in (left := preview({"topic_count": 5}).content[0]["text"]) and "Which industry" in left
    ran_today(agent_db)
    text = preview({"industry": "IT"}).content[0]["text"]
    assert "1. Today's research is already there (IT: 10 topics" in text
    assert "2. How many new topics, if I research again?" in text
    assert "How many" in preview({"industry": "IT", "if_run_today": "again"}).content[0]["text"]


def test_the_answers_start_the_run_without_a_second_card(agent_db, research):  # noqa: F811
    ask = {"questions": [
        {"question": "Which industry should I research?", "header": "Industry", "options": [
            {"label": "IT", "description": "9 blogs"}, {"label": "Another industry", "description": "Needs blogs"}]},
        {"question": "How many new topics?", "header": "Topics", "options": [
            {"label": "10", "description": "Most"}, {"label": "5", "description": "Fewer"}]}]}
    use_model(tool_response(("run_research", {})), tool_response(("ask_user", ask)),
              tool_response(("run_research", {"industry": "IT", "topic_count": 5})), text_response("Done."))
    chat = new_chat(agent_db, JOY)
    events = turn(chat, JOY, text=COMMAND)
    assert not research.calls and len(of_type(events, "questions")[0]["questions"]) == 2
    events = turn(chat, JOY, answers={"Which industry should I research?": "IT", "How many new topics?": "5"})
    assert not of_type(events, "confirm") and research.calls == [{"industry": "IT", "refresh": False, "count": 5}]


def test_only_industries_with_blogs_are_offered(agent_db, research):  # noqa: F811
    with agent_db() as s:
        s.add_all([Industry(id=2, name="Retail"), Industry(id=3, name="Health")])
    assert "Retail" not in preview({}).content[0]["text"]  # only IT has blogs
    with agent_db() as s:
        s.add(Source(source_type="blog", category="Blog", url="https://r.example", industry_id=2))
    out = preview({})
    assert not out.is_error and "“IT” (9 blog sources), “Retail” (1 blog source)." in out.content[0]["text"]
    assert "for Retail" in preview({"industry": "retail", "topic_count": 10}).lines[0]
    assert preview({"industry": "Health"}).is_error


def test_no_blog_sources_says_where_to_add_them(agent_db):  # noqa: F811
    out = preview({})
    assert out.is_error and "Sources page" in out.content[0]["text"]


# ---------------------------------------------------------------------------
# Stop, and runs that go wrong


def test_stop_ends_the_run_at_the_next_step_and_saves_nothing(agent_db, research):  # noqa: F811
    chat = new_chat(agent_db, JOY)
    research.on_step = lambda: run_manager.cancel(chat)
    use_model(tool_response(("run_research", IT10)), text_response("never said"))
    events = turn(chat, JOY, text=COMMAND)
    assert [e["step"] for e in of_type(events, "progress")] == ["sources"]
    assert not of_type(events, "card") and of_type(events, "run_completed")[0]["status"] == "stopped"
    with agent_db() as s:
        assert s.query(Topic).count() == 0 and s.query(Job).one().status == "failed"


def test_an_unexpected_error_goes_back_to_the_model(agent_db, research):  # noqa: F811
    research.error = RuntimeError("the network is down")
    out, text = call(IT10)
    assert out.is_error and "the network is down" in text
    with agent_db() as s:
        assert s.query(Job).one().status == "failed"


def test_someone_else_researching_now_is_said(agent_db, research):  # noqa: F811
    research.result = ResearchRunResult(industry="IT", ist_date=TODAY, status="in_progress")
    out, text = call(IT10)
    assert out.is_error and "someone else is researching IT" in text


def test_a_failed_run_with_no_topics_says_why(agent_db, research):  # noqa: F811
    research.result = ResearchRunResult(industry="IT", ist_date=TODAY, status="failed", warnings=["All blogs were unreadable."])
    out, text = call(IT10)
    assert out.is_error and "All blogs were unreadable." in text and not out.cards


def test_the_last_good_topics_are_marked_as_earlier(agent_db, research):  # noqa: F811
    research.result = ResearchRunResult(industry="IT", ist_date="2026-12-17", status="ok", from_cache=True,
                                        topics=[found(1, id=5)], warnings=["Today's run failed (x)."])
    out, text = call(IT10)
    assert out.cards[0]["made"] == "earlier" and out.cards[0]["ist_date"] == "2026-12-17"
    assert "Today's research failed" in text


def test_the_card_says_what_to_check_and_what_came_from_the_web(agent_db, research):  # noqa: F811
    research.result = ResearchRunResult(industry="IT", ist_date=TODAY, status="partial", warnings=["9 short of 10."], topics=[
        found(1, source_type="web_news", needs_review=True, review_reason="Borderline pillar", sources=[])])
    out, text = call(IT10)
    topic = out.cards[0]["topics"][0]
    assert topic["from_web"] and topic["review_reason"] == "Borderline pillar" and topic["sources"] == 1
    assert out.cards[0]["notes"] == ["9 short of 10."] and "Note: 9 short of 10." in text


# ---------------------------------------------------------------------------
# the pipeline's side


def test_steps_are_silent_when_no_one_listens():
    progress.step("sources", "Reading 9 blog sources")
    heard = []
    with progress.listen(lambda name, text: heard.append(name)):
        progress.step("topics", "Writing topics")
    progress.step("save", "Saving")
    assert heard == ["topics"]


def test_a_stopped_run_gives_its_lock_back(monkeypatch):
    ran = []

    class Conn:
        def execute(self, statement, params):
            ran.append(str(statement))
            return SimpleNamespace(scalar=lambda: True)

        def close(self):
            ran.append("close")

    monkeypatch.setattr(pipeline, "engine", SimpleNamespace(connect=Conn))
    with contextlib.suppress(progress.ResearchStopped):
        with pipeline._run_lock(None, "IT", TODAY):
            raise progress.ResearchStopped()
    assert "unlock" in ran[1] and ran[2] == "close"


# ---------------------------------------------------------------------------
# the topics a person selects


def act(name: str, args: dict, person=JOY):
    c = ctx()
    c.user_id = person.id
    out = execute_tool(c, {"id": "t1", "name": name, "input": args})
    return out, out.content[0]["text"]


def ids_by_rank(get_session) -> list[int]:
    with get_session() as s:
        return [t.id for t in s.query(Topic).order_by(Topic.rank)]


def test_only_the_selected_topics_are_shown_latest_first(agent_db, research):  # noqa: F811
    ran_today(agent_db)
    ids = ids_by_rank(agent_db)
    assert act("select_topics", {"topic_ids": [ids[2], ids[6]], "selected": True})[1].endswith("now has 2 selected.")
    act("select_topics", {"topic_ids": [ids[0]], "selected": True})
    out, text = act("list_selected_topics", {})
    card = out.cards[0]
    assert (card["kind"], card["made"]) == ("topics", "selected")
    assert [t["topic_id"] for t in card["topics"]] == [ids[0], ids[6], ids[2]]
    assert [t["rank"] for t in card["topics"]] == [1, 2, 3] and "Saved 5" not in text
    assert card["topics"][0]["caption"] == "c" and card["topics"][0]["source_list"] == []
    act("select_topics", {"topic_ids": [ids[6]], "selected": False})
    assert [t["topic_id"] for t in act("list_selected_topics", {})[0].cards[0]["topics"]] == [ids[0], ids[2]]


def test_a_selection_is_private_and_deleted_topics_leave_it(agent_db, research):  # noqa: F811
    ran_today(agent_db, topics=2)
    ids = ids_by_rank(agent_db)
    act("select_topics", {"topic_ids": ids, "selected": True})
    out, text = act("list_selected_topics", {}, MIA)
    assert not out.is_error and not out.cards and "press Select" in text
    with agent_db() as s:
        s.delete(s.get(Topic, ids[0]))
    assert [t["topic_id"] for t in act("list_selected_topics", {})[0].cards[0]["topics"]] == [ids[1]]


def test_all_the_topics_newest_first_from_any_date(agent_db, research, monkeypatch):  # noqa: F811
    assert not act("show_topics", {})[0].cards  # none yet
    ran_today(agent_db)
    ids = ids_by_rank(agent_db)
    with agent_db() as s:
        old, typed = s.get(Topic, ids[0]), s.get(Topic, ids[1])
        old.created_at = datetime.now(timezone.utc) - timedelta(days=500)
        old.topic_name = "Copilot in Outlook"
        typed.is_own_topic = True
        total = s.query(Topic).count()
    out, text = act("show_topics", {})
    card = out.cards[0]
    assert (card["kind"], card["made"], card["total"], len(card["topics"])) == ("topics", "all", total, total)
    assert card["topics"][-1]["topic_id"] == ids[0]  # the oldest last, however old
    assert [t["rank"] for t in card["topics"]] == list(range(1, total + 1)) and card["notes"] == []
    assert [t["topic_id"] for t in card["topics"] if t["by_hand"]] == [ids[1]] and "added by hand" in text
    assert f"[topic {ids[0]}]" in text and "don't list them again" in text

    card = act("show_topics", {"query": "outlook copilot"})[0].cards[0]
    assert (card["made"], [t["topic_id"] for t in card["topics"]]) == ("matching", [ids[0]])
    assert card["notes"] == ["Topics about “outlook copilot”."]
    assert ids[0] not in [t["topic_id"] for t in act("show_topics", {"days": 30})[0].cards[0]["topics"]]
    out, text = act("show_topics", {"query": "outlook", "days": 7})
    assert not out.is_error and not out.cards and "no topics about “outlook” from the last 7 days" in text

    monkeypatch.setattr(research_tool, "POPUP_TEXT", 1)  # the popup reads the other topics itself
    first, second = act("show_topics", {})[0].cards[0]["topics"][:2]
    assert "caption" in first and "caption" not in second

    monkeypatch.setattr(research_tool, "ALL_SHOWN", 3)
    card = act("show_topics", {})[0].cards[0]
    assert (len(card["topics"]), card["total"]) == (3, total) and f"newest 3 of {total}" in card["notes"][0]


def test_an_unknown_topic_changes_nothing(agent_db, research):  # noqa: F811
    ran_today(agent_db, topics=1)
    out, _ = act("select_topics", {"topic_ids": [*ids_by_rank(agent_db), 999], "selected": True})
    assert out.is_error and not act("list_selected_topics", {})[0].cards


def test_the_select_button_saves_the_same_selection(agent_db, research, monkeypatch):  # noqa: F811
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app import activity
    from app.auth import CurrentUser, get_current_user
    from app.routers import topics as topics_router

    ran_today(agent_db, topics=3)
    ids = ids_by_rank(agent_db)
    monkeypatch.setattr(topics_router, "get_session", agent_db)
    app = FastAPI()
    app.include_router(topics_router.router)
    client = TestClient(app)
    assert client.get("/topics/selected").status_code in (401, 403)  # signed in only
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=JOY.id, email="j@x", name="Joy", role="user")
    for _ in range(2):  # pressing twice changes nothing more
        assert client.put(f"/topics/{ids[1]}/selected", json={"selected": True}).json() == {"topic_ids": [ids[1]]}
    assert client.get("/topics/selected").json() == {"topic_ids": [ids[1]]}
    assert client.put("/topics/999/selected", json={"selected": True}).status_code == 404
    assert len(act("list_selected_topics", {})[0].cards[0]["topics"]) == 1
    with agent_db() as s:
        rows = s.query(AuditLog).filter(AuditLog.action.in_(activity.PICK_ACTIONS)).all()
        assert len(rows) == 1 and rows[0].action in activity.DATA_ACTIONS  # not in the Activity log
    assert client.put(f"/topics/{ids[1]}/selected", json={"selected": False}).json() == {"topic_ids": []}
