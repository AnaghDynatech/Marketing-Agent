"""GET /topics/{id} (app/routers/topics.py): one topic, shaped like the items of GET /topics, for the Assistant's
work panel. It needs a sign-in, and GET /topics/own still reaches its own route."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth import CurrentUser, get_current_user
from app.db.models import Topic
from app.routers import topics
from agent_fakes import ADA, agent_db  # noqa: F401


@pytest.fixture
def client(agent_db, monkeypatch):
    monkeypatch.setattr(topics, "get_session", agent_db)
    app = FastAPI()
    app.include_router(topics.router)
    return app, TestClient(app)


def signed_in(app):
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=ADA.id, email="ada@dynatechconsultancy.com", name=ADA.name, role=ADA.role
    )


def test_one_topic_has_the_list_shape(agent_db, client):
    app, http = client
    signed_in(app)
    with agent_db() as s:
        t = Topic(industry_id=1, topic_name="Copilot drafts sales emails", caption="Copilot drafts emails.",
                  short_brief="What it does.", source_type="blog", source_link="https://ms.example/copilot", score=8)
        s.add(t)
        s.flush()
        topic_id = t.id
    body = http.get(f"/topics/{topic_id}").json()
    listed = http.get("/topics").json()["items"][0]
    assert body == listed
    assert body["topic_name"] == "Copilot drafts sales emails" and body["industry"] == "IT"
    assert http.get("/topics/999").status_code == 404


def test_it_needs_a_sign_in_and_leaves_own_topics_alone(agent_db, client):
    app, http = client
    assert http.get("/topics/1").status_code == 401
    signed_in(app)
    assert http.get("/topics/own", params={"industry": "IT"}).status_code == 200
