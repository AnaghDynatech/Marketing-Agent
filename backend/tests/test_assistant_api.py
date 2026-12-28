"""The Assistant page's API (app/routers/assistant.py): chats are private to their owner, a message starts a run whose
events stream live (and can be re-read from a later point), questions are answered, Go ahead / Not now on an action,
Stop, the notebook's rules (anyone adds; Marketing Head, Director and Admin change) with its Activity-log rows, and the
Admin's usage numbers (app/routers/admin.py), which never show what a chat says.
"""
from __future__ import annotations

import json
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.llm.fake import text_response, tool_response
from agent.llm.types import ToolSpec
from agent.outcome import ToolOutcome
from agent.runs import run_manager
from agent.tools import registry
from app import activity
from app.auth import CurrentUser, get_current_user
from app.db.models import AgentConversation, AgentMessage, AgentNote, AgentRun, AgentTraceEvent, AuditLog
from app.routers import admin, assistant
from agent_fakes import ADA, JOY, MIA, agent_db, use_model  # noqa: F401

QUESTION = {
    "questions": [
        {"question": "Which channel?", "header": "Channel",
         "options": [{"label": "LinkedIn", "description": "Posts"}, {"label": "YouTube", "description": "Videos"}]}
    ]
}


@pytest.fixture
def api(agent_db, monkeypatch):
    monkeypatch.setattr(admin, "get_session", agent_db)
    app = FastAPI()
    app.include_router(assistant.router)
    app.include_router(admin.router)
    who = {"person": ADA}

    def current_user():
        p = who["person"]
        return CurrentUser(id=p.id, email=f"{p.name.lower()}@dynatechconsultancy.com", name=p.name, role=p.role)

    app.dependency_overrides[get_current_user] = current_user
    client = TestClient(app)

    def as_(person):
        who["person"] = person
        return client

    client.as_ = as_
    return client


def events_of(body: str) -> list[dict]:
    out = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "data" in lines:
            out.append({"id": lines.get("id"), **json.loads(lines["data"])})
    return out


def send(client, chat_id: str, text: str) -> dict:
    r = client.post(f"/assistant/conversations/{chat_id}/messages", json={"text": text})
    assert r.status_code == 202, r.text
    run_manager.get(r.json()["run_id"]).join(10)
    return r.json()


def test_a_chat_from_message_to_streamed_reply(api):
    use_model(tool_response(("list_assets", {})), text_response("No brand assets yet."))
    chat = api.post("/assistant/conversations", json={}).json()
    assert chat["title"] == "New chat" and chat["active_run_id"] is None

    sent = send(api, chat["id"], "Which logos do we have?")
    assert sent["message"]["role"] == "user"
    assert sent["message"]["content"] == [{"type": "text", "text": "Which logos do we have?"}]

    r = api.get(f"/assistant/runs/{sent['run_id']}/events")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = events_of(r.text)
    assert [e["id"] for e in events] == [str(i) for i in range(len(events))]
    types = [e["type"] for e in events]
    assert types[0] == "run_started" and types[-1] == "run_completed"
    assert "tool_call" in types and "tool_message" in types and "title" in types
    assert "".join(e["text"] for e in events if e["type"] == "text_delta") == "No brand assets yet."

    later = events_of(api.get(f"/assistant/runs/{sent['run_id']}/events?after=3").text)
    assert later[0]["id"] == "3" and later == events[3:]

    full = api.get(f"/assistant/conversations/{chat['id']}").json()
    assert full["title"] == "Which logos do we have?"
    assert [m["role"] for m in full["messages"]] == ["user", "assistant", "tool", "assistant"]
    assert all("context_state" not in m["meta"] for m in full["messages"])
    assert "provider_raw" not in full["messages"][1]
    assert api.get("/assistant/conversations").json()[0]["id"] == chat["id"]


def test_someone_elses_chat_is_not_found(api):
    use_model(text_response("Hi Ada"))
    chat_id = api.post("/assistant/conversations", json={"title": "Ada's chat"}).json()["id"]
    run_id = send(api, chat_id, "Hello")["run_id"]

    joy = api.as_(JOY)
    assert joy.get("/assistant/conversations").json() == []
    assert joy.get(f"/assistant/conversations/{chat_id}").status_code == 404
    assert joy.patch(f"/assistant/conversations/{chat_id}", json={"title": "Mine"}).status_code == 404
    assert joy.post(f"/assistant/conversations/{chat_id}/messages", json={"text": "Hi"}).status_code == 404
    assert joy.post(f"/assistant/conversations/{chat_id}/stop").status_code == 404
    assert joy.delete(f"/assistant/conversations/{chat_id}").status_code == 404
    assert joy.get(f"/assistant/runs/{run_id}/events").status_code == 404
    assert api.as_(MIA).get(f"/assistant/conversations/{chat_id}").status_code == 404  # roles don't open chats


def test_the_up_arrow_gets_only_the_persons_own_messages_oldest_first(api):
    use_model(*[text_response("Hi") for _ in range(3)])
    first = api.post("/assistant/conversations", json={"title": "One"}).json()["id"]
    second = api.post("/assistant/conversations", json={"title": "Two"}).json()["id"]
    send(api, first, "Show my topics")
    send(api, second, "Make it shorter")
    send(api, first, "And the videos?")
    assert api.get("/assistant/prompts").json() == ["Show my topics", "Make it shorter", "And the videos?"]
    assert api.as_(JOY).get("/assistant/prompts").json() == []


def test_questions_and_answers(api):
    use_model(tool_response(("ask_user", QUESTION)), text_response("LinkedIn it is."))
    chat_id = api.post("/assistant/conversations", json={}).json()["id"]
    assert api.post(f"/assistant/conversations/{chat_id}/answer", json={"answers": {}}).status_code == 409

    run_id = send(api, chat_id, "What did we post?")["run_id"]
    events = events_of(api.get(f"/assistant/runs/{run_id}/events").text)
    assert events[-1]["status"] == "waiting_user"
    asked = next(e for e in events if e["type"] == "questions")
    pending = api.get(f"/assistant/conversations/{chat_id}").json()["messages"][-1]
    assert pending["status"] == "pending" and pending["meta"]["questions"][0]["header"] == "Channel"
    assert pending["id"] == asked["message_id"]

    r = api.post(f"/assistant/conversations/{chat_id}/answer", json={"answers": {"Which channel?": "LinkedIn"}})
    assert r.status_code == 202 and r.json()["message"]["status"] == "complete"
    run_manager.get(r.json()["run_id"]).join(10)
    messages = api.get(f"/assistant/conversations/{chat_id}").json()["messages"]
    assert messages[-1]["content"] == [{"type": "text", "text": "LinkedIn it is."}]


def test_one_reply_at_a_time_and_stop(api, agent_db):
    use_model()
    chat_id = api.post("/assistant/conversations", json={}).json()["id"]
    with agent_db() as s:
        number = s.query(AgentConversation.id).filter_by(public_id=chat_id).scalar()
    run_manager.active[number] = 999
    run_manager.runs[999] = type("H", (), {"done": False, "id": 999, "cancelled": False})()
    r = api.post(f"/assistant/conversations/{chat_id}/messages", json={"text": "Hi"})
    assert r.status_code == 409 and "still answering" in r.json()["detail"]
    assert api.get(f"/assistant/conversations/{chat_id}").json()["active_run_id"] == 999
    assert api.post(f"/assistant/conversations/{chat_id}/stop").json() == {"stopping": True}
    assert run_manager.runs[999].cancelled is True


def test_a_chat_goes_by_a_random_uuid_never_its_number(api, agent_db):
    use_model(text_response("Hello"), text_response("Hello again"))
    chats = [api.post("/assistant/conversations", json={}).json()["id"] for _ in range(2)]
    assert len(set(chats)) == 2
    for chat_id in chats:
        assert str(uuid.UUID(chat_id)) == chat_id
    with agent_db() as s:
        number = s.query(AgentConversation.id).filter_by(public_id=chats[0]).scalar()
    for path in ("", "/files"):
        assert api.get(f"/assistant/conversations/{number}{path}").status_code == 404
    for path in ("/messages", "/stop"):
        assert api.post(f"/assistant/conversations/{number}{path}", json={"text": "Hi"}).status_code == 404
    assert api.delete(f"/assistant/conversations/{number}").status_code == 404

    run_id = send(api, chats[0], "Hi")["run_id"]
    events = events_of(api.get(f"/assistant/runs/{run_id}/events").text)
    told = {e["conversation_id"] for e in events if "conversation_id" in e}
    assert told == {chats[0]}  # the live events too, which the page matches with its chats
    assert api.get(f"/assistant/conversations/{chats[0]}").json()["id"] == chats[0]


def test_an_empty_message_is_refused(api):
    use_model()
    chat_id = api.post("/assistant/conversations", json={}).json()["id"]
    assert api.post(f"/assistant/conversations/{chat_id}/messages", json={"text": "   "}).status_code == 400


def test_rename_and_delete(api, agent_db):
    use_model(text_response("Hello"))
    chat_id = api.post("/assistant/conversations", json={}).json()["id"]
    send(api, chat_id, "Hi")
    assert api.patch(f"/assistant/conversations/{chat_id}", json={"title": "Greetings"}).json()["title"] == "Greetings"
    assert api.delete(f"/assistant/conversations/{chat_id}").status_code == 204
    assert api.get(f"/assistant/conversations/{chat_id}").status_code == 404
    with agent_db() as s:
        assert s.query(AgentMessage).count() == s.query(AgentRun).count() == s.query(AgentTraceEvent).count() == 0


def test_a_finished_run_that_is_gone_is_404(api):
    assert api.get("/assistant/runs/12345/events").status_code == 404


# ---------------------------------------------------------------------------
# the notebook


def test_notebook_permissions_and_activity_log(api, agent_db):
    joy = api.as_(JOY)
    r = joy.post("/assistant/notes", json={"kind": "rule", "title": "No competitors", "content": "Never mention AWS."})
    assert r.status_code == 201
    note = r.json()
    assert (note["created_by"], note["by_user_name"], note["status"]) == ("person", "Joy", "active")
    assert joy.get("/assistant/notes").json()["can_edit"] is False
    assert joy.patch(f"/assistant/notes/{note['id']}", json={"status": "archived"}).status_code == 403
    assert joy.post("/assistant/notes", json={"kind": "gossip", "title": "t", "content": "c"}).status_code == 422

    mia = api.as_(MIA)
    assert mia.get("/assistant/notes").json()["can_edit"] is True
    r = mia.patch(f"/assistant/notes/{note['id']}", json={"content": "Never mention AWS or Google."})
    assert r.status_code == 200 and r.json()["updated_by_name"] == "Mia"
    r = mia.patch(f"/assistant/notes/{note['id']}", json={"status": "archived"})
    assert r.json()["status"] == "archived"
    assert mia.patch("/assistant/notes/999", json={"status": "archived"}).status_code == 404
    assert mia.patch(f"/assistant/notes/{note['id']}", json={"status": "deleted"}).status_code == 400
    assert mia.get("/assistant/notes").json()["notes"] == []
    assert len(mia.get("/assistant/notes?include_archived=true").json()["notes"]) == 1

    with agent_db() as s:
        log = activity.page(s, activity.Filters(kind="notes"))
    assert [i["summary"] for i in log["items"]] == [
        "Archived a note in the Assistant's notebook",
        "Changed a note in the Assistant's notebook",
        "Added a note to the Assistant's notebook",
    ]
    assert [i["user"]["name"] for i in log["items"]] == ["Mia", "Mia", "Joy"]
    assert log["items"][1]["extra"] == ["Rule · changed its text"]
    assert log["items"][0]["item"] == {"title": "No competitors", "link": None}
    assert {i["kind"] for i in log["items"]} == {"note"}


def test_a_note_saved_by_the_assistant_says_so_in_the_log(agent_db):
    with agent_db() as s:
        s.add(AuditLog(user_id=JOY.id, action="assistant_note_added", entity_type="assistant_note", entity_id="1",
                       details={"kind": "preference", "title": "Short captions", "by": "assistant"}))
        s.add(AuditLog(user_id=JOY.id, action="sign_in", entity_type="user", entity_id=str(JOY.id), details={}))
    with agent_db() as s:
        items = activity.page(s, activity.Filters(kind="notes"))["items"]
    assert len(items) == 1
    assert items[0]["summary"] == "Added a note to the Assistant's notebook (done by the Assistant in their chat)"
    assert items[0]["extra"] == ["Preference"]


# ---------------------------------------------------------------------------
# Go ahead / Not now


def test_go_ahead_and_not_now(api, monkeypatch):
    ran: list[dict] = []

    def make(ctx, a):
        ran.append(a)
        return ToolOutcome.text(f"Made {a['what']}.")

    registry._load()
    monkeypatch.setitem(registry.TOOLS, "make_thing", registry.Tool(
        ToolSpec("make_thing", "Make a thing.", registry.obj({"what": {"type": "string"}}, ["what"])),
        make, None, lambda ctx, a: registry.ConfirmPreview(title=f"Make {a['what']}?", lines=["It takes a minute."]),
    ))
    use_model(
        tool_response(("make_thing", {"what": "a post"})), text_response("Done."),
        tool_response(("make_thing", {"what": "another"})), text_response("OK, not now."),
    )
    chat_id = api.post("/assistant/conversations", json={}).json()["id"]
    confirm = f"/assistant/conversations/{chat_id}/confirm"
    r = api.post(confirm, json={"approved": True})
    assert r.status_code == 409 and r.json()["detail"] == "There is nothing waiting for your go-ahead in this chat."

    run_id = send(api, chat_id, "Make a post")["run_id"]
    events = events_of(api.get(f"/assistant/runs/{run_id}/events").text)
    assert events[-1]["status"] == "waiting_user"
    card = next(e for e in events if e["type"] == "confirm")
    pending = api.get(f"/assistant/conversations/{chat_id}").json()["messages"][-1]
    assert pending["id"] == card["message_id"] and pending["status"] == "pending"
    assert pending["meta"]["confirm"]["title"] == "Make a post?"
    assert api.post(f"/assistant/conversations/{chat_id}/answer", json={"answers": {}}).status_code == 409
    assert api.as_(JOY).post(confirm, json={"approved": True}).status_code == 404  # not Joy's chat

    r = api.as_(ADA).post(confirm, json={"approved": True})
    assert r.status_code == 202 and r.json()["message"]["meta"]["confirm"]["decision"] == "approved"
    run_manager.get(r.json()["run_id"]).join(10)
    assert ran == [{"what": "a post"}]
    messages = api.get(f"/assistant/conversations/{chat_id}").json()["messages"]
    assert messages[-2]["meta"]["confirm"]["ran"] is True
    assert messages[-1]["content"] == [{"type": "text", "text": "Done."}]

    send(api, chat_id, "And another")
    r = api.post(confirm, json={"approved": False, "note": "Next week"})
    assert r.status_code == 202 and r.json()["message"]["status"] == "complete"
    run_manager.get(r.json()["run_id"]).join(10)
    assert ran == [{"what": "a post"}]
    assert api.post(confirm, json={}).status_code == 422


# ---------------------------------------------------------------------------
# the Admin's usage numbers


def test_the_usage_pages_are_admin_only_and_show_numbers_not_chats(api, agent_db):
    use_model(tool_response(("list_assets", {})), text_response("The secret launch is on Friday."))
    chat_id = api.post("/assistant/conversations", json={"title": "Secret launch"}).json()["id"]
    send(api, chat_id, "Secret: which logos do we have?")
    with agent_db() as s:  # what a post action adds: the action and the writer's model call
        run = s.query(AgentRun).one()
        s.add(AgentTraceEvent(run_id=run.id, seq=90, type="tool_call", name="generate_post",
                              data={"is_error": False, "input": {"topic_id": 1}, "output": "Secret draft"}))
        s.add(AgentTraceEvent(run_id=run.id, seq=91, type="tool_llm", name="gpt-content", input_tokens=1000,
                              output_tokens=200, data={"tool": "generate_post", "purpose": "content", "cached_tokens": 50}))
        tokens_in = run.input_tokens

    for person in (JOY, MIA):
        assert api.as_(person).get("/admin/assistant/usage").status_code == 403
        assert api.as_(person).get("/admin/assistant/runs").status_code == 403
    ada = api.as_(ADA)
    assert ada.get("/admin/assistant/usage?days=0").status_code == 422
    assert ada.get("/admin/assistant/usage?days=91").status_code == 422

    r = ada.get("/admin/assistant/usage?days=7")
    assert r.status_code == 200 and "ecret" not in r.text and "logos" not in r.text
    usage = r.json()
    assert usage["days"] == 7
    assert {k: usage["totals"][k] for k in ("people", "chats", "replies", "pipeline_calls", "posts_made", "errors")} == {
        "people": 1, "chats": 1, "replies": 1, "pipeline_calls": 1, "posts_made": 1, "errors": 0,
    }
    person = usage["people"][0]
    assert (person["name"], person["role"], person["input_tokens"]) == ("Ada", "admin", tokens_in)
    assert person["model_calls"] >= 2 and person["last_used"]
    models = {m["model"]: m for m in usage["models"]}
    assert models["gpt-content"] == {"model": "gpt-content", "use": ["posts"], "calls": 1, "input_tokens": 1000,
                                     "output_tokens": 200, "cached_tokens": 50}
    assert "assistant" in models["fake-model"]["use"]

    r = ada.get(f"/admin/assistant/runs?days=7&user_id={ADA.id}")
    assert r.status_code == 200 and "ecret" not in r.text and "logos" not in r.text
    replies = r.json()
    assert replies["total"] == 1 and replies["page_size"] == 25
    item = replies["items"][0]
    assert (item["name"], item["status"], item["pipeline_calls"]) == ("Ada", "done", 1)
    assert sorted((t["name"], t["count"], t["failed"]) for t in item["tools"]) == [
        ("Looked at brand assets", 1, 0), ("Made a post", 1, 0),
    ]
    assert ada.get(f"/admin/assistant/runs?user_id={JOY.id}").json()["items"] == []
