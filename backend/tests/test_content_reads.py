"""The Content, Approved and Approvals lists and a single post are read together, not one by one: the
database is remote (about a quarter of a second a query), so the number of queries must stay the same however many posts there are. And a post's
image is kept by the browser.

No real database: an in-memory SQLite database stands in for Postgres.
"""
from __future__ import annotations

import contextlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth import CurrentUser
from app.db.models import (
    ApprovalRequest,
    Base,
    Industry,
    Platform,
    Post,
    PostPlatform,
    PostVersion,
    SelectedContent,
    Topic,
    User,
)
from app.routers import assets, content


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, future=True)

    @contextlib.contextmanager
    def get_session():
        session = factory()
        try:
            yield session
            session.commit()
        finally:
            session.close()

    monkeypatch.setattr(content, "get_session", get_session)
    with get_session() as s:
        s.add_all([Industry(id=1, name="IT"), Platform(id=1, name="LinkedIn", is_enabled=True, tone_rules={}),
                   User(id=1, email="joy@example.com", name="Joy", role="user")])
    get_session.engine = engine
    return get_session


def add_posts(get_session, first: int, last: int) -> None:
    """Approved posts, each on its own topic, with two versions."""
    with get_session() as s:
        for n in range(first, last + 1):
            s.add(Topic(id=n, industry_id=1, topic_name=f"Topic {n}", caption="c", short_brief="b", source_type="blog",
                        source_link="https://example.com", score=80))
            s.flush()
            s.add(Post(id=n, topic_id=n, owner_id=1, industry_id=1, status="Ready to post"))
            s.flush()
            s.add(PostPlatform(post_id=n, platform_id=1, status="Ready to post"))
            for v in (1, 2):
                s.add(PostVersion(post_id=n, platform_id=1, version_number=v, caption=f"Caption {n}.{v}",
                                  hashtags=["#IT"], is_chosen=v == 2, is_approved=v == 2))
            s.add(SelectedContent(post_id=n, topic_id=n, platform_id=1, version_number=2, caption=f"Caption {n}.2",
                                  hashtags=["#IT"], image_text="Text"))


def counted(get_session, read) -> tuple[int, object]:
    """How many queries `read` made, and its answer."""
    seen: list[str] = []

    def note(conn, cursor, statement, *rest):
        seen.append(statement)

    event.listen(get_session.engine, "before_cursor_execute", note)
    try:
        answer = read()
    finally:
        event.remove(get_session.engine, "before_cursor_execute", note)
    return len(seen), answer


@pytest.mark.parametrize(
    "read, most",
    [(lambda: content.list_posts(industry="IT"), 4), (lambda: content.list_selected_content(industry="IT"), 2)],
    ids=["content", "approved"],
)
def test_more_posts_do_not_mean_more_queries(db, read, most):
    add_posts(db, 1, 1)
    one, answer = counted(db, read)
    assert len(answer) == 1
    add_posts(db, 2, 9)
    nine, answer = counted(db, read)
    assert {a["topic_name"] for a in answer} == {f"Topic {n}" for n in range(1, 10)}
    assert one == nine <= most


def test_one_post_is_read_in_four_queries(db):
    add_posts(db, 1, 1)
    count, post = counted(db, lambda: content.get_post(1))
    assert count <= 4
    assert [v["version_number"] for v in post["platforms"][0]["versions"]] == [1, 2]


def test_more_requests_do_not_mean_more_queries(db):
    ada = CurrentUser(2, "ada@example.com", "Ada", "admin")
    pending = lambda: content.list_approval_requests(status="pending", stage=None, current_user=ada)  # noqa: E731
    with db() as s:
        s.add(User(id=2, email="ada@example.com", name="Ada", role="admin"))
    assert counted(db, pending) == (1, [])
    add_posts(db, 1, 9)  # version 2 of each is approved already
    with db() as s:
        s.add(ApprovalRequest(post_id=1, platform_id=1, version_number=1, requested_by_id=1))
    one, _ = counted(db, pending)
    with db() as s:
        s.add_all([ApprovalRequest(post_id=n, platform_id=1, version_number=n % 2 + 1, requested_by_id=1)
                   for n in range(2, 10)])
        s.add(ApprovalRequest(post_id=1, platform_id=1, version_number=2, requested_by_id=1, status="approved",
                              reviewed_by_id=2))
    nine, rows = counted(db, pending)
    assert one == nine == 2
    assert {(r["topic_name"], r["caption"], r["requested_by"], r["platform"]) for r in rows} == {
        ("Topic 1", "Caption 1.1", "Joy", "LinkedIn"),
        *((f"Topic {n}", f"Caption {n}.{n % 2 + 1}", "Joy", "LinkedIn") for n in range(2, 10)),
    }
    # The approved version itself isn't blocked; the other version of each post is, in words.
    assert all((r["approve_blocked"] is None) == (r["version_number"] == 2) for r in rows)
    blocked = [r["approve_blocked"] for r in rows if r["version_number"] == 1]
    assert all(b.endswith("Send this version back instead.") for b in blocked)
    done = content.list_approval_requests(status="approved", stage=None, current_user=ada)
    assert [(r["reviewed_by"], r["approve_blocked"]) for r in done] == [("Ada", None)]


def test_the_browser_keeps_a_posts_image(monkeypatch, tmp_path):
    (tmp_path / "a.png").write_bytes(b"png")
    monkeypatch.setattr(content, "resolve_generated_image_path", lambda name: tmp_path / name)
    app = FastAPI()
    app.include_router(content.router)
    client = TestClient(app)
    kept = client.get("/content/images/a.png")
    assert kept.content == b"png" and kept.headers["cache-control"] == "private, max-age=31536000, immutable"
    missing = client.get("/content/images/b.png")
    assert missing.status_code == 404 and "cache-control" not in missing.headers


def test_the_browser_keeps_a_brand_file(monkeypatch, tmp_path):
    (tmp_path / "logo.png").write_bytes(b"png")
    monkeypatch.setattr(assets, "resolve_asset_path", lambda name: tmp_path / name)
    app = FastAPI()
    app.include_router(assets.router)
    client = TestClient(app)
    kept = client.get("/assets/files/logo.png")
    assert kept.content == b"png" and kept.headers["cache-control"] == "private, max-age=31536000, immutable"
    missing = client.get("/assets/files/gone.png")
    assert missing.status_code == 404 and "cache-control" not in missing.headers
