"""Shared set-up for the Assistant's tests: an in-memory SQLite database in place of Postgres (agent.store and the
Content router read it), three people, and helpers to run a turn with the scripted model (agent/llm/fake.py)."""
from __future__ import annotations

import contextlib
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from agent import store
from agent.llm import set_provider
from agent.llm.fake import FakeProvider
from agent.loop import Person
from agent.runs import run_manager
from agent.turns import begin_turn, start_run
from app.db.models import AgentConversation, AgentMessage, Base, Industry, Platform, User
from app.routers import content as content_router

ADA = Person(1, "Ada", "admin")
JOY = Person(2, "Joy", "user")
MIA = Person(3, "Mia", "marketing_head")


@pytest.fixture
def agent_db(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, future=True)

    @contextlib.contextmanager
    def get_session():
        session = factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    monkeypatch.setattr(store, "get_session", get_session)
    monkeypatch.setattr(content_router, "get_session", get_session)
    for name in ("AGENT_MAX_STEPS", "AGENT_COMPACTION_TRIGGER_RATIO", "AGENT_COMPACTION_KEEP_TURNS", "AGENT_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    with get_session() as s:
        s.add_all([
            User(id=p.id, email=f"{p.name.lower()}@dynatechconsultancy.com", name=p.name, role=p.role)
            for p in (ADA, JOY, MIA)
        ])
        s.add(Industry(id=1, name="IT"))
        s.add(Platform(id=1, name="LinkedIn", is_enabled=True))
    run_manager.runs.clear()
    run_manager.active.clear()
    yield get_session
    set_provider(None)
    engine.dispose()


def use_model(*script: Any, side_script: list | None = None, context_window: int = 200_000) -> FakeProvider:
    provider = FakeProvider(list(script), side_script=side_script, context_window=context_window)
    set_provider(provider)
    return provider


def new_chat(get_session, person=ADA, title: str = "New chat") -> int:
    with get_session() as s:
        conv = AgentConversation(user_id=person.id, title=title)
        s.add(conv)
        s.flush()
        return conv.id


def turn(chat_id: int, person=ADA, **kwargs) -> list[dict]:
    """Send a message (text=...) or answers (answers=..., note=...) and wait for the run; returns its events."""
    t = begin_turn(chat_id, person, **kwargs)
    handle = start_run(t, person)
    handle.join(15)
    assert handle.done, "the run did not finish"
    return handle.events


def messages(get_session, chat_id: int) -> list[AgentMessage]:
    with get_session() as s:
        rows = s.query(AgentMessage).filter_by(conversation_id=chat_id).order_by(AgentMessage.id).all()
        s.expunge_all()
        return rows


def of_type(events: list[dict], type_: str) -> list[dict]:
    return [e for e in events if e["type"] == type_]


def text_of(message) -> str:
    """All text the model was given in one ChatMessage (text blocks and tool results)."""
    out = []
    for b in message.content:
        if b.get("type") == "text":
            out.append(b["text"])
        elif b.get("type") == "tool_result":
            out.extend(c.get("text", "") for c in b.get("content", []))
    return "\n".join(out)
