"""The Assistant's agent loop (agent/loop.py, agent/context.py, agent/turns.py) with the scripted model: tool calls and
their results, errors returned to the model, the step limit, Stop, questions that pause a run, summaries of long chats,
shortening of old results, and the notebook snapshot frozen on the message that started each run.
"""
from __future__ import annotations

from collections.abc import Iterator

import pytest

from agent import loop
from agent.context import INTERRUPTED, _clear_old_results, _sanitize
from agent.llm.fake import FakeProvider, text_response, tool_response
from agent.llm.types import ChatMessage, StreamEvent
from agent.runs import run_manager
from agent.tools import registry
from agent.turns import TurnError, begin_turn
from app.db.models import AgentConversation, AgentMessage, AgentNote, AgentRun, AgentTraceEvent, Topic
from agent_fakes import ADA, JOY, agent_db, messages, new_chat, of_type, text_of, turn, use_model  # noqa: F401

QUESTION = {
    "questions": [
        {
            "question": "Which period should I look at?",
            "header": "Period",
            "options": [
                {"label": "Last 2 weeks", "description": "Recent topics only"},
                {"label": "Last 3 months", "description": "A wider view"},
            ],
        }
    ]
}


def add_topic(get_session, name="Copilot in Business Central") -> int:
    with get_session() as s:
        t = Topic(
            industry_id=1, topic_name=name, caption="Caption", short_brief="What Copilot now does in BC.",
            source_type="blog", source_link="https://example.com/copilot", score=8,
        )
        s.add(t)
        s.flush()
        return t.id


def test_tool_call_result_and_final_answer(agent_db):
    add_topic(agent_db)
    model = use_model(tool_response(("list_topics", {"days": 14})), text_response("We covered **Copilot in BC**."))
    chat = new_chat(agent_db)

    events = turn(chat, text="Which topics did we cover?")

    kinds = [e["type"] for e in events]
    assert kinds[0] == "run_started" and kinds[-1] == "run_completed"
    # the row reads plainly from the start, before the input is known
    assert of_type(events, "tool_started")[0]["label"] == "Looking up recent topics"
    call = of_type(events, "tool_call")[0]
    assert call["label"] == "Looking up recent topics" and call["name"] == "list_topics"
    result = of_type(events, "tool_result")[0]
    assert result["ok"] is True and result["summary"] == "Found 1 topic"
    assert "".join(e["text"] for e in of_type(events, "text_delta")) == "We covered **Copilot in BC**."
    assert of_type(events, "run_completed")[0]["status"] == "done"
    assert of_type(events, "run_completed")[0]["usage"]["steps"] == 2

    # the second model call read the tool result
    assert "Copilot in Business Central" in text_of(model.calls[1]["messages"][-1])
    # every tool is offered, the model chooses
    assert {t.name for t in model.calls[0]["tools"]} >= {"list_topics", "search_posts", "ask_user", "save_note"}

    rows = messages(agent_db, chat)
    assert [m.role for m in rows] == ["user", "assistant", "tool", "assistant"]
    assert [m.parent_id for m in rows[1:]] == [rows[0].id, rows[1].id, rows[2].id]
    assert rows[2].meta["tools"][rows[1].content[0]["id"]]["summary"] == "Found 1 topic"
    with agent_db() as s:
        conv = s.get(AgentConversation, chat)
        assert conv.current_leaf_id == rows[-1].id
        assert conv.title == "Which topics did we cover?"  # the fake model: the start of the first message
        run = s.query(AgentRun).one()
        assert (run.status, run.steps, run.input_tokens, run.output_tokens) == ("done", 2, 200, 40)
        assert run.ended_at is not None and run.model == "fake-model"
        traces = [t.type for t in s.query(AgentTraceEvent).order_by(AgentTraceEvent.seq)]
        assert traces == ["llm_call", "tool_call", "llm_call"]
    assert of_type(events, "title")[0]["title"] == "Which topics did we cover?"


@pytest.mark.parametrize(
    "call,expected",
    [
        (("list_topics", {"limit": "ten"}), "Invalid input: input.limit must be integer"),
        (("read_topic", {}), "input.topic_id is required"),
        (("delete_post", {"post_id": 1}), "Unknown tool 'delete_post'"),
    ],
)
def test_bad_tool_calls_come_back_as_errors_and_the_run_goes_on(agent_db, call, expected):
    model = use_model(tool_response(call), text_response("Sorry, let me fix that."))
    chat = new_chat(agent_db)
    events = turn(chat, text="Hi")
    result = of_type(events, "tool_result")[0]
    assert result["ok"] is False and expected in result["summary"]
    sent = model.calls[1]["messages"][-1].content[0]
    assert sent["is_error"] is True and expected in sent["content"][0]["text"]
    assert of_type(events, "run_completed")[0]["status"] == "done"


def test_a_tool_that_crashes_is_an_error_result(agent_db, monkeypatch):
    def broken(ctx, a):
        raise RuntimeError("database went away")

    registry._load()
    monkeypatch.setitem(registry.TOOLS, "list_assets", registry.Tool(registry.TOOLS["list_assets"].spec, broken))
    model = use_model(tool_response(("list_assets", {})), text_response("The asset list failed."))
    events = turn(new_chat(agent_db), text="Logos?")
    assert "list_assets failed: RuntimeError: database went away" in of_type(events, "tool_result")[0]["summary"]
    assert len(model.calls) == 2


def test_step_limit_pauses_with_a_notice(agent_db, monkeypatch):
    monkeypatch.setenv("AGENT_MAX_STEPS", "2")
    use_model(*[tool_response(("list_assets", {})) for _ in range(5)])
    events = turn(new_chat(agent_db), text="Loop forever")
    assert of_type(events, "notice")[0]["message"] == loop.STEP_LIMIT_NOTICE
    assert of_type(events, "run_completed")[0]["usage"]["steps"] == 2


class StopsMidway(FakeProvider):
    """Writes half an answer, then the person presses Stop."""

    def __init__(self, chat_id: int) -> None:
        super().__init__()
        self.chat_id = chat_id

    def stream(self, **kwargs) -> Iterator[StreamEvent]:
        yield StreamEvent(type="text", text="Half an ans")
        run_manager.cancel(self.chat_id)
        yield StreamEvent(type="text", text="wer")
        yield StreamEvent(type="done", response=text_response("Half an answer"))


def test_stop_keeps_what_was_written(agent_db):
    from agent.llm import set_provider

    chat = new_chat(agent_db)
    set_provider(StopsMidway(chat))
    events = turn(chat, text="Write a lot")
    assert of_type(events, "run_completed")[0]["status"] == "stopped"
    assert of_type(events, "message_completed")[0]["status"] == "stopped"
    last = messages(agent_db, chat)[-1]
    assert (last.role, last.status, last.content) == ("assistant", "stopped", [{"type": "text", "text": "Half an ans"}])
    with agent_db() as s:
        assert s.query(AgentRun).one().status == "stopped"
        assert s.get(AgentConversation, chat).title == "New chat"  # no title for a stopped first turn


def test_one_run_at_a_time_per_chat(agent_db):
    use_model()
    chat = new_chat(agent_db)
    run_manager.active[chat] = 999
    run_manager.runs[999] = type("H", (), {"done": False})()
    with pytest.raises(TurnError) as e:
        begin_turn(chat, ADA, text="Again")
    assert e.value.status_code == 409


def test_someone_elses_chat_is_not_found(agent_db):
    use_model()
    chat = new_chat(agent_db, ADA)
    with pytest.raises(TurnError) as e:
        begin_turn(chat, JOY, text="Let me in")
    assert e.value.status_code == 404


def test_a_question_pauses_the_run_and_the_answer_resumes_it(agent_db):
    model = use_model(tool_response(("ask_user", QUESTION)), text_response("Here are the last 2 weeks."))
    chat = new_chat(agent_db)

    events = turn(chat, text="What did we post?")
    assert of_type(events, "run_completed")[0]["status"] == "waiting_user"
    asked = of_type(events, "questions")[0]
    assert asked["questions"][0]["header"] == "Period" and asked["questions"][0]["multi_select"] is False
    pending = messages(agent_db, chat)[-1]
    assert (pending.role, pending.status, pending.id) == ("tool", "pending", asked["message_id"])
    with agent_db() as s:
        assert s.get(AgentConversation, chat).title == "What did we post?"  # titled while waiting too

    events = turn(chat, answers={"Which period should I look at?": "Last 2 weeks"}, note="LinkedIn only")
    assert of_type(events, "run_completed")[0]["status"] == "done"
    answered = model.calls[1]["messages"][-1]
    result = answered.content[0]
    assert result["type"] == "tool_result" and "pending" not in result
    assert result["content"][0]["text"] == (
        "The person answered:\n- Which period should I look at? -> Last 2 weeks\nAlso, the person added: LinkedIn only"
    )
    assert "<current_state>" in text_of(answered)  # a fresh snapshot on the answer
    rows = messages(agent_db, chat)
    assert [m.role for m in rows] == ["user", "assistant", "tool", "assistant"]
    assert rows[2].status == "complete" and rows[2].meta["answers"] == {"Which period should I look at?": "Last 2 weeks"}


def test_typing_while_a_question_waits_answers_it(agent_db):
    model = use_model(tool_response(("ask_user", QUESTION)), text_response("OK."))
    chat = new_chat(agent_db)
    turn(chat, text="Topics?")
    turn(chat, text="just this month")
    rows = messages(agent_db, chat)
    assert [m.role for m in rows] == ["user", "assistant", "tool", "assistant"]  # no extra user message
    assert model.calls[1]["messages"][-1].content[0]["content"][0]["text"] == "The person replied: just this month"


def test_answering_when_nothing_is_asked_is_refused(agent_db):
    use_model(text_response("Hello"))
    chat = new_chat(agent_db)
    turn(chat, text="Hi")
    with pytest.raises(TurnError) as e:
        begin_turn(chat, ADA, answers={"q": "a"})
    assert e.value.status_code == 409


def test_a_question_asked_with_other_tools_runs_them_first(agent_db):
    add_topic(agent_db)
    use_model(tool_response(("list_topics", {}), ("ask_user", QUESTION)))
    chat = new_chat(agent_db)
    events = turn(chat, text="Topics?")
    assert of_type(events, "tool_result")[0]["name"] == "list_topics"
    pending = messages(agent_db, chat)[-1]
    assert [b.get("pending", False) for b in pending.content] == [False, True]


def test_the_notebook_snapshot_is_frozen_on_the_message_that_started_the_run(agent_db):
    with agent_db() as s:
        s.add(AgentNote(kind="rule", title="No competitors", content="Never mention AWS or Google.", status="active"))
    model = use_model(
        tool_response(("save_note", {"kind": "preference", "title": "Short captions", "content": "Keep captions short."})),
        text_response("Saved note 2."),
        text_response("Two notes."),
    )
    chat = new_chat(agent_db)
    events = turn(chat, text="Remember: short captions.")
    assert of_type(events, "notebook_updated")
    first = text_of(model.calls[0]["messages"][0])
    assert "Never mention AWS or Google." in first and "Keep captions short." not in first
    assert "# Person\nAda (Admin)" in first and "# Today\n" in first
    # within the run the snapshot does not change; the tool result reports the new note
    second = model.calls[1]["messages"]
    assert "Keep captions short." not in text_of(second[0])
    assert "Saved note 2" in text_of(second[-1])

    turn(chat, text="What rules do we follow?")
    third = model.calls[2]["messages"]
    assert text_of(third[0]) == first  # the old snapshot stays as it was (prompt cache)
    assert "Keep captions short." in text_of(third[-1])  # the new message has the new notebook


def test_a_long_chat_is_summarized_keeping_the_last_turns(agent_db, monkeypatch):
    monkeypatch.setenv("AGENT_COMPACTION_KEEP_TURNS", "2")
    chat = new_chat(agent_db)
    with agent_db() as s:
        parent = None
        for i in range(4):
            for role, text in (("user", f"Question {i} " + "x" * 4000), ("assistant", f"Answer {i}")):
                m = AgentMessage(conversation_id=chat, parent_id=parent, role=role, content=[{"type": "text", "text": text}])
                s.add(m)
                s.flush()
                parent = m.id
        s.get(AgentConversation, chat).current_leaf_id = parent
    model = use_model(text_response("Done."), side_script=[text_response("- They asked questions 0-2.")], context_window=8_000)

    events = turn(chat, text="Question 4")

    assert of_type(events, "notice")[0]["message"] == loop.SUMMARIZED_NOTICE
    call = model.calls[-1]
    assert "# Summary of the earlier part of this chat\n- They asked questions 0-2." in call["system"]
    sent = [text_of(m) for m in call["messages"]]
    assert sent[0].startswith("Question 3") and not any(t.startswith("Question 0") for t in sent)
    with agent_db() as s:
        conv = s.get(AgentConversation, chat)
        assert conv.summary == "- They asked questions 0-2."
        upto = s.get(AgentMessage, conv.summary_upto_id)
        assert upto.content[0]["text"] == "Answer 2"
        assert "compaction" in [t.type for t in s.query(AgentTraceEvent)]


def test_old_tool_results_are_shortened():
    long = "y" * 2_000

    def tool_turn(i):
        return [
            ChatMessage("user", [{"type": "text", "text": f"Q{i}"}]),
            ChatMessage("assistant", [{"type": "tool_use", "id": f"c{i}", "name": "read_video", "input": {}}]),
            ChatMessage("user", [{"type": "tool_result", "tool_use_id": f"c{i}", "content": [{"type": "text", "text": long}]}]),
        ]

    msgs = tool_turn(0) + tool_turn(1) + tool_turn(2)
    _clear_old_results(msgs)
    old = msgs[2].content[0]["content"][0]["text"]
    assert len(old) < 1_400 and old.endswith("run the tool again if you need it]")
    assert msgs[5].content[0]["content"][0]["text"] == long and msgs[8].content[0]["content"][0]["text"] == long


def test_a_tool_call_without_a_result_gets_a_stand_in():
    msgs = _sanitize([
        ChatMessage("user", [{"type": "text", "text": "Q"}]),
        ChatMessage("assistant", [
            {"type": "tool_use", "id": "a", "name": "list_assets", "input": {}},
            {"type": "tool_use", "id": "b", "name": "list_topics", "input": {}},
        ]),
        ChatMessage("user", [
            {"type": "tool_result", "tool_use_id": "a", "content": [{"type": "text", "text": "ok"}]},
            {"type": "text", "text": "<current_state>"},
        ]),
        ChatMessage("assistant", [{"type": "tool_use", "id": "c", "name": "list_assets", "input": {}}]),
    ])
    assert [b.get("tool_use_id") for b in msgs[2].content] == ["a", "b", None]
    assert msgs[2].content[1]["content"][0]["text"] == INTERRUPTED
    assert msgs[4].content[0]["tool_use_id"] == "c" and msgs[4].content[0]["is_error"] is True


def test_cut_off_tool_calls_are_not_run(agent_db):
    use_model(tool_response(("save_note", {"kind": "rule", "title": "T", "content": "C"}), stop_reason="max_tokens"),
              text_response("Retrying smaller."))
    events = turn(new_chat(agent_db), text="Save it")
    assert of_type(events, "tool_result")[0]["ok"] is False
    with agent_db() as s:
        assert s.query(AgentNote).count() == 0


def test_a_model_error_ends_the_run_with_a_plain_message(agent_db):
    from agent.llm.types import LLMError

    def fail(system, messages, tools):
        raise LLMError("The AI model could not be reached: timeout")

    use_model(fail)
    chat = new_chat(agent_db)
    events = turn(chat, text="Hi")
    assert of_type(events, "error")[0]["message"] == "The AI model could not be reached: timeout"
    assert of_type(events, "run_completed")[0]["status"] == "error"
    with agent_db() as s:
        run = s.query(AgentRun).one()
        assert run.status == "error" and "timeout" in run.error
        assert s.get(AgentConversation, chat).title == "New chat"


def test_runs_cut_off_by_a_restart_are_marked(agent_db):
    chat = new_chat(agent_db)
    with agent_db() as s:
        s.add(AgentRun(conversation_id=chat, user_id=ADA.id, status="running"))
        s.add(AgentRun(conversation_id=chat, user_id=ADA.id, status="done"))
    assert loop.fail_interrupted_runs() == 1
    with agent_db() as s:
        assert sorted(r.status for r in s.query(AgentRun)) == ["done", "error"]


# ---------------------------------------------------------------------------
# actions that wait for the person's go-ahead (the "Go ahead?" card)


@pytest.fixture
def gated(monkeypatch):
    """A test action that asks first ('make_thing'), and a plain tool that presses Stop while it runs."""
    from agent.llm.types import ToolSpec
    from agent.outcome import ToolOutcome

    ran: list[dict] = []

    def make(ctx, a):
        ran.append(a)
        return ToolOutcome.text(f"Made {a['what']}.", summary="Made it", cards=[{"kind": "post", "post_id": 5}])

    def preview(ctx, a):
        if a["what"] == "nothing":
            return ToolOutcome.error("There is nothing to make.")
        return registry.ConfirmPreview(title=f"Make {a['what']}?", lines=["One line"], warnings=["Careful"])

    def presses_stop(ctx, a):
        run_manager.cancel(ctx.conversation_id)
        return ToolOutcome.text("Looked.")

    registry._load()
    monkeypatch.setitem(registry.TOOLS, "make_thing", registry.Tool(
        ToolSpec("make_thing", "Make a thing.", registry.obj({"what": {"type": "string"}}, ["what"])),
        make, lambda a: f"Making {a.get('what') or 'it'}", preview,
    ))
    monkeypatch.setitem(registry.TOOLS, "look_and_stop", registry.Tool(
        ToolSpec("look_and_stop", "Look.", registry.obj({}, [])), presses_stop,
    ))
    return ran


def test_an_action_waits_for_go_ahead_and_runs_in_the_next_reply(agent_db, gated):
    add_topic(agent_db)
    model = use_model(
        tool_response(("list_topics", {}), ("make_thing", {"what": "a post"})), text_response("Made it for you."),
    )
    chat = new_chat(agent_db)

    events = turn(chat, text="Make a post")
    assert of_type(events, "run_completed")[0]["status"] == "waiting_user"
    assert [e["name"] for e in of_type(events, "tool_result")] == ["list_topics"]  # the other tool ran
    asked = of_type(events, "confirm")[0]
    card = asked["confirm"]
    assert (card["title"], card["lines"], card["warnings"], card["decision"]) == ("Make a post?", ["One line"], ["Careful"], None)
    assert (card["name"], card["input"], card["label"]) == ("make_thing", {"what": "a post"}, "Making a post")
    pending = messages(agent_db, chat)[-1]
    assert (pending.role, pending.status, pending.id) == ("tool", "pending", asked["message_id"])
    assert [b.get("pending", False) for b in pending.content] == [False, True]
    assert pending.content[1]["content"][0]["text"] == loop.WAITING_FOR_GO_AHEAD
    assert gated == []

    events = turn(chat, approved=True)
    assert gated == [{"what": "a post"}]
    kinds = [e["type"] for e in events]
    action_key = f"r{events[0]['run_id']}a"
    assert kinds[:7] == ["run_started", "message_started", "tool_started", "tool_call", "card", "tool_result", "message_started"]
    assert all(e["key"] == action_key for e in events[1:6])
    assert of_type(events, "card")[0]["card"] == {"kind": "post", "post_id": 5}
    assert of_type(events, "run_completed")[0]["status"] == "done"
    sent = model.calls[1]["messages"][-1]
    assert [b["content"][0]["text"] for b in sent.content if b["type"] == "tool_result"][1] == "Made a post."
    rows = messages(agent_db, chat)
    assert [m.role for m in rows] == ["user", "assistant", "tool", "assistant"]
    done = rows[2]
    assert done.status == "complete" and all("pending" not in b for b in done.content)
    assert done.meta["confirm"]["decision"] == "approved" and done.meta["confirm"]["ran"] is True
    assert done.meta["cards"] == [{"kind": "post", "post_id": 5}]
    assert sorted(a["name"] for a in done.meta["tools"].values()) == ["list_topics", "make_thing"]


def test_not_now_tells_the_model_and_runs_nothing(agent_db, gated):
    model = use_model(tool_response(("make_thing", {"what": "a post"})), text_response("Fine."))
    chat = new_chat(agent_db)
    turn(chat, text="Make a post")
    events = turn(chat, approved=False, note="Not this week")
    assert gated == [] and of_type(events, "tool_call") == []
    told = model.calls[1]["messages"][-1].content[0]
    assert told["content"][0]["text"] == (
        "The person did not go ahead with this action, so it was not done. They wrote instead: Not this week"
    )
    row = [m for m in messages(agent_db, chat) if m.role == "tool"][0]
    assert row.meta["confirm"]["decision"] == "declined" and row.meta["confirm"]["note"] == "Not this week"


def test_typing_while_an_action_waits_means_not_that(agent_db, gated):
    model = use_model(tool_response(("make_thing", {"what": "a post"})), text_response("A video then."))
    chat = new_chat(agent_db)
    turn(chat, text="Make a post")
    turn(chat, text="make a video instead")
    assert gated == []
    rows = messages(agent_db, chat)
    assert [m.role for m in rows] == ["user", "assistant", "tool", "assistant"]  # no extra user message
    assert model.calls[1]["messages"][-1].content[0]["content"][0]["text"].endswith("They wrote instead: make a video instead")


def test_go_ahead_and_answers_need_the_right_thing_waiting(agent_db, gated):
    use_model(text_response("Hello"), tool_response(("make_thing", {"what": "a post"})))
    chat = new_chat(agent_db)
    turn(chat, text="Hi")
    with pytest.raises(TurnError) as e:
        begin_turn(chat, ADA, approved=True)
    assert e.value.status_code == 409 and "nothing waiting for your go-ahead" in e.value.message
    turn(chat, text="Make a post")
    with pytest.raises(TurnError) as e:
        begin_turn(chat, ADA, answers={"q": "a"})
    assert e.value.status_code == 409


def test_one_action_at_a_time(agent_db, gated):
    model = use_model(
        tool_response(("make_thing", {"what": "a post"}), ("make_thing", {"what": "another"})), text_response("Done."),
    )
    chat = new_chat(agent_db)
    events = turn(chat, text="Make two")
    assert [e["confirm"]["title"] for e in of_type(events, "confirm")] == ["Make a post?"]
    second = of_type(events, "tool_result")[0]
    assert second["ok"] is False and second["summary"] == loop.ONE_ACTION[:160]
    turn(chat, approved=True)
    assert gated == [{"what": "a post"}]
    calls = [b for b in model.calls[1]["messages"][-2].content if b["type"] == "tool_use"]
    results = {b["tool_use_id"]: b for b in model.calls[1]["messages"][-1].content if b["type"] == "tool_result"}
    assert [results[c["id"]]["is_error"] for c in calls] == [False, True]  # matched by id, not by order
    assert results[calls[0]["id"]]["content"][0]["text"] == "Made a post."


def test_questions_come_before_actions(agent_db, gated):
    use_model(tool_response(("ask_user", QUESTION), ("make_thing", {"what": "a post"})))
    chat = new_chat(agent_db)
    events = turn(chat, text="Make a post")
    assert of_type(events, "confirm") == [] and len(of_type(events, "questions")) == 1
    refused = of_type(events, "tool_result")[0]
    assert refused["name"] == "make_thing" and refused["summary"] == loop.QUESTIONS_FIRST[:160]
    pending = messages(agent_db, chat)[-1]
    assert "confirm" not in pending.meta and pending.meta["questions"]


def test_an_action_that_cannot_be_done_returns_at_once(agent_db, gated):
    model = use_model(tool_response(("make_thing", {"what": "nothing"})), text_response("There's nothing to make."))
    events = turn(new_chat(agent_db), text="Make nothing")
    assert of_type(events, "confirm") == [] and of_type(events, "run_completed")[0]["status"] == "done"
    sent = model.calls[1]["messages"][-1].content[0]
    assert sent["is_error"] is True and sent["content"][0]["text"] == "There is nothing to make."
    assert gated == []


def test_stop_between_tools_skips_the_rest(agent_db, gated):
    add_topic(agent_db)
    use_model(tool_response(("look_and_stop", {}), ("list_topics", {}), ("make_thing", {"what": "a post"})))
    chat = new_chat(agent_db)
    events = turn(chat, text="Look, list and make")
    assert of_type(events, "run_completed")[0]["status"] == "stopped"
    assert of_type(events, "confirm") == [] and gated == []
    saved = messages(agent_db, chat)[-1]
    texts = [b["content"][0]["text"] for b in saved.content]
    assert texts == ["Looked.", loop.STOPPED_TOOL, loop.STOPPED_TOOL]
    assert saved.status == "complete"


def test_an_allowed_action_that_never_ran_is_not_run_later_without_asking(agent_db, gated):
    from agent.turns import NOT_RUN_INTERRUPTED, decide_pending_action

    model = use_model(tool_response(("make_thing", {"what": "a post"})), text_response("Shall I try again?"))
    chat = new_chat(agent_db)
    turn(chat, text="Make a post")
    with agent_db() as s:  # Go ahead was recorded, then the app restarted before the run could do it
        pending = s.get(AgentConversation, chat).current_leaf_id
        decide_pending_action(s.get(AgentMessage, pending), True, None)
    turn(chat, text="Did it work?")
    assert gated == []
    rows = messages(agent_db, chat)
    assert [m.role for m in rows] == ["user", "assistant", "tool", "user", "assistant"]
    assert rows[2].status == "complete" and rows[2].meta["confirm"]["interrupted"] is True
    history = model.calls[1]["messages"]
    assert any(NOT_RUN_INTERRUPTED in text_of(m) for m in history)


def test_a_sent_message_is_saved_in_few_trips_to_the_database(agent_db):  # noqa: F811
    """The person waits for it, and the database is remote: every statement counts."""
    from sqlalchemy import event

    chat = new_chat(agent_db, ADA)
    use_model(text_response("Hi."))
    turn(chat, ADA, text="Hello")
    with agent_db() as s:
        public_id, engine = s.get(AgentConversation, chat).public_id, s.get_bind()
    ran: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda c, cur, sql, *a: ran.append(sql.split()[0]))
    started = begin_turn(public_id, ADA, text="And again")  # by the id in the address, as the page sends it
    assert ran == ["SELECT", "INSERT", "UPDATE", "INSERT"]
    assert started.conversation_id == chat and started.message["content"][0]["text"] == "And again"
    assert messages(agent_db, chat)[-1].parent_id == messages(agent_db, chat)[-2].id
    with pytest.raises(TurnError) as e:
        begin_turn(public_id, JOY, text="Let me in")
    assert e.value.status_code == 404
    with pytest.raises(TurnError) as e:
        begin_turn("no-such-chat", ADA, text="Hello")
    assert e.value.status_code == 404
