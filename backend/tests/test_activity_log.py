"""The Admin's Activity log: sign-ins and failed attempts are recorded (app/routers/auth.py), and GET /admin/activity
lists the audit log as plain lines (app/activity.py), admin-only, with filters and pages.

No real database, network or Microsoft: an in-memory SQLite database stands in for Postgres, and Microsoft's ID tokens
are signed with a key the test makes.
"""
from __future__ import annotations

import contextlib
import json
import time
from datetime import date, datetime, timedelta, timezone

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import activity, auth, entra
from app.auth import CurrentUser, get_current_user, hash_password
from app.db.models import AuditLog, Base, Industry, Post, SavedVideo, User
from app.db.models import Topic as TopicRow
from app.db.models import Video as VideoRow
from app.routers import admin as admin_router
from app.routers import auth as auth_router
from linkedin_fakes import no_network  # noqa: F401

TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PASSWORD = "correct horse battery staple"
ADA, JOY = 1, 2  # an Admin and a User, both with a password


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
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    monkeypatch.setattr(auth_router, "get_session", get_session)
    monkeypatch.setattr(admin_router, "get_session", get_session)
    monkeypatch.setattr(auth, "_SECRET_KEY", "test-secret-key")
    monkeypatch.setenv("ENTRA_TENANT_ID", TENANT)
    monkeypatch.setenv("ENTRA_CLIENT_ID", CLIENT)
    monkeypatch.delenv("ENTRA_ALLOWED_DOMAINS", raising=False)
    monkeypatch.setattr(entra, "_signing_key", lambda id_token, settings: KEY.public_key())
    hashed = hash_password(PASSWORD)
    with get_session() as s:
        s.add_all([
            User(id=ADA, email="ada@dynatechconsultancy.com", name="Ada", role="admin", password_hash=hashed),
            User(id=JOY, email="joy@dynatechconsultancy.com", name="Joy", role="user", password_hash=hashed),
            User(id=3, email="priya@dynatechconsultancy.com", name="Priya", role="user", password_hash=None),
        ])
    return get_session


@pytest.fixture
def client(db):
    app = FastAPI()
    app.include_router(auth_router.router)
    app.include_router(admin_router.router)
    client = TestClient(app)

    def as_user(user_id: int | None) -> TestClient:
        if user_id is None:
            app.dependency_overrides.pop(get_current_user, None)
        else:
            role = "admin" if user_id == ADA else "user"
            app.dependency_overrides[get_current_user] = lambda: CurrentUser(user_id, "x@y.z", "X", role)
        return client

    return as_user


def microsoft_token(email: str) -> str:
    now = int(time.time())
    claims = {"iss": f"https://login.microsoftonline.com/{TENANT}/v2.0", "aud": CLIENT, "tid": TENANT, "iat": now,
              "nbf": now, "exp": now + 3600, "name": "Priya", "preferred_username": email}
    return jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": "test-key"})


def rows(db) -> list[tuple]:
    with db() as s:
        return [(r.action, r.user_id, r.details) for r in s.query(AuditLog).order_by(AuditLog.id)]


# --- recording sign-ins ---------------------------------------------------------------------------------------------
def test_a_password_sign_in_is_recorded(client, db):
    resp = client(None).post("/auth/login", json={"email": " Joy@dynatechconsultancy.com ", "password": PASSWORD})
    assert resp.status_code == 200
    assert rows(db) == [("sign_in", JOY, {"method": "password", "ip": "testclient"})]


@pytest.mark.parametrize("email, password, user_id, reason", [
    ("joy@dynatechconsultancy.com", "Tr0ub4dor&3", JOY, "wrong password"),
    ("nobody@dynatechconsultancy.com", PASSWORD, None, "no account with this email"),
    ("priya@dynatechconsultancy.com", PASSWORD, 3, "this account signs in with Microsoft"),
])
def test_a_failed_password_sign_in_is_recorded_without_the_password(client, db, email, password, user_id, reason):
    resp = client(None).post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 401 and resp.json()["detail"] == "Invalid email or password."
    assert rows(db) == [("sign_in_failed", user_id,
                         {"method": "password", "email_typed": email, "reason": reason, "ip": "testclient"})]
    assert password not in json.dumps(rows(db))


def test_a_microsoft_sign_in_records_where_it_came_from(client, db):
    assert client(None).post("/auth/microsoft", json={"id_token": microsoft_token("Priya@dynatechconsultancy.com")}
                             ).status_code == 200
    assert rows(db) == [("microsoft_sign_in", 3, {"created": False, "method": "microsoft", "ip": "testclient"})]


def test_refused_microsoft_sign_ins_are_recorded(client, db, monkeypatch):
    client(None).post("/auth/microsoft", json={"id_token": microsoft_token("x@gmail.com")})
    client(None).post("/auth/microsoft", json={"id_token": "not-a-token"})
    monkeypatch.delenv("ENTRA_TENANT_ID")  # not set up: a setup problem, not an attempt
    client(None).post("/auth/microsoft", json={"id_token": microsoft_token("x@gmail.com")})
    assert rows(db) == [
        ("sign_in_failed", None, {"method": "microsoft", "email_typed": "x@gmail.com",
                                  "reason": "email domain not allowed", "ip": "testclient"}),
        ("sign_in_failed", None, {"method": "microsoft", "email_typed": None,
                                  "reason": "Microsoft sign-in couldn't be verified", "ip": "testclient"}),
    ]


# --- the log --------------------------------------------------------------------------------------------------------
def add(db, action: str, user_id: int | None = ADA, entity_type="post", entity_id="1", details=None, at=None) -> None:
    with db() as s:
        s.add(AuditLog(user_id=user_id, action=action, entity_type=entity_type, entity_id=entity_id,
                       details=details, created_at=at or datetime.now(timezone.utc)))


def log(client, **params) -> dict:
    resp = client(ADA).get("/admin/activity", params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_only_an_admin_sees_the_log(client):
    assert client(JOY).get("/admin/activity").status_code == 403


def test_rows_read_as_plain_lines_newest_first(client, db):
    now = datetime.now(timezone.utc)
    add(db, "sign_in", entity_type="user", details={"method": "password", "ip": "10.0.0.5"}, at=now - timedelta(3))
    add(db, "schedule_post", details={"title": "Copilot", "scheduled_for_utc": "2027-01-03T04:30:00+00:00"},
        at=now - timedelta(2))
    add(db, "publish_post", details={"title": "Copilot", "scheduled": True,
                                     "post_url": "https://www.linkedin.com/feed/update/urn:li:share:1/"},
        at=now - timedelta(1))
    add(db, "sign_in_failed", user_id=None, entity_type="user", entity_id=None,
        details={"method": "password", "email_typed": "who@x.com", "reason": "wrong password", "ip": "10.0.0.9"},
        at=now)
    body = log(client)
    assert body["total"] == 4 and body["page"] == 1
    assert [(i["summary"], i["kind"], i["tone"]) for i in body["items"]] == [
        ("Sign-in failed: wrong password", "sign_in", "danger"),
        ("Posted on LinkedIn at its scheduled time", "posting", None),
        ("Scheduled for 3 Jan 2027, 10:00 IST", "posting", None),
        ("Signed in with email and password", "sign_in", None),
    ]
    failed, published = body["items"][0], body["items"][1]
    assert failed["user"] is None and failed["extra"] == ["Email typed: who@x.com", "From 10.0.0.9"]
    assert published["user"] == {"id": ADA, "name": "Ada", "email": "ada@dynatechconsultancy.com"}
    assert published["post_url"] == "https://www.linkedin.com/feed/update/urn:li:share:1/"
    assert published["item"] == {"title": "Copilot (deleted)", "link": None}


def test_an_item_links_while_it_exists_and_older_rows_look_up_its_title(client, db):
    with db() as s:
        s.add(Industry(id=1, name="IT"))
        s.flush()
        s.add(TopicRow(id=5, industry_id=1, topic_name="Fabric in 2027", caption="c", short_brief="b",
                       source_type="blog", source_link="https://example.com/a", score=80))
        s.flush()
        s.add(Post(id=1, owner_id=JOY, industry_id=1, topic_id=5, status="Posted"))
        s.add(VideoRow(id=9, industry_id=1, video_id="abc", url="https://youtu.be/abc", title="Copilot demo",
                       duration_seconds=90, channel="Microsoft"))
        s.flush()
        s.add(SavedVideo(id=4, video_id=9, status="ready", file_link="v.mp4"))
    add(db, "mark_posted", details={"platform": "LinkedIn"})
    add(db, "schedule_video", entity_type="video", entity_id="9", details={"saved_video_id": 4})
    add(db, "update_user_role", entity_type="user", entity_id=str(JOY), details={"old_role": "user",
                                                                                 "new_role": "director"})
    items = log(client)["items"]
    assert [(i["summary"], i["item"]) for i in items] == [
        ("Changed a role from User to Director", {"title": "Joy", "link": None}),
        ("Scheduled the video to post", {"title": "Copilot demo", "link": "/saved-videos?open=4"}),
        ("Marked as posted (posted by hand)", {"title": "Fabric in 2027", "link": "/content/posts/1"}),
    ]


def test_filters_by_kind_person_and_ist_days(client, db):
    ist_midnight = datetime(2026, 12, 21, 18, 30, tzinfo=timezone.utc)  # 22 Dec 00:00 IST
    add(db, "sign_in", user_id=JOY, entity_type="user", at=ist_midnight - timedelta(minutes=1))  # 21 Dec IST
    add(db, "publish_post", user_id=JOY, at=ist_midnight + timedelta(minutes=1))  # 22 Dec IST
    add(db, "content_generate", user_id=ADA, at=ist_midnight + timedelta(hours=2))
    assert [i["action"] for i in log(client, kind="sign_ins")["items"]] == ["sign_in"]
    assert [i["action"] for i in log(client, kind="posting")["items"]] == ["publish_post"]
    assert [i["action"] for i in log(client, user_id=JOY)["items"]] == ["publish_post", "sign_in"]
    day = log(client, date_from="2026-12-22", date_to="2026-12-22")["items"]
    assert [i["action"] for i in day] == ["content_generate", "publish_post"]
    assert client(ADA).get("/admin/activity", params={"date_from": "2026-12-23", "date_to": "2026-12-22"}
                           ).status_code == 400
    assert client(ADA).get("/admin/activity", params={"kind": "everything"}).status_code == 422


def test_rows_that_only_keep_data_are_left_out(client, db):
    """Where a version's lines come from and a topic's sources are kept in audit_log too; they are data, not
    something someone did (the post itself shows as "Wrote a post"), so no view of the log lists them."""
    add(db, "content_generate", details={"via": "assistant", "chat_id": 3})
    add(db, "version_citations", entity_type="post_version", entity_id="11", details={"via": "assistant"})
    add(db, "topic_sources", entity_type="topic", entity_id="5", details={})
    for kind in ("all", "assistant"):
        body = log(client, kind=kind)
        assert body["total"] == 1 and [i["action"] for i in body["items"]] == ["content_generate"]


def test_fifty_rows_a_page(client, db):
    start = datetime.now(timezone.utc) - timedelta(hours=1)
    for n in range(55):
        add(db, "content_generate", at=start + timedelta(seconds=n))
    first, second = log(client), log(client, page=2)
    assert (first["total"], len(first["items"]), len(second["items"])) == (55, 50, 5)
    assert first["items"][0]["id"] == 55 and second["items"][-1]["id"] == 1


def test_unknown_actions_still_read_as_words():
    assert activity.describe("some_new_thing", None) == "Some new thing"
    assert activity.describe("content_delete", {"was_on_linkedin": True, "deleted_on_linkedin": []}) == (
        "Deleted the post (it was posted by hand, so it may still be on LinkedIn)")
    assert activity.describe("remove_from_linkedin", {"removed_on_linkedin": True}) == (
        "Removed from LinkedIn (back in Ready to post)")


def test_a_video_post_says_how_long_each_step_took():
    timings = {"upload": 362.4, "processing": 84.0, "post": 1.6, "total": 448.0}
    lines = activity._extra("publish_video", {"timings": timings})
    assert [line.replace("\u00a0", " ") for line in lines] == [
        "Took 7 min 28 s", "Upload 6 min 2 s · LinkedIn processing 1 min 24 s · Creating the post 2 s"]
    assert "2\u00a0s" in lines[1] and "1\u00a0min" in lines[1]  # a number never wraps away from its unit
    failed = {"message": "LinkedIn could not be reached. Please try again.", "timings": {"upload": 0.3, "total": 0.3}}
    assert [line.replace("\u00a0", " ") for line in activity._extra("publish_video_failed", failed)] == [
        "LinkedIn could not be reached. Please try again.", "Took under 1 s", "Upload under 1 s"]
    assert activity._extra("publish_video", {"scheduled": True}) == []  # rows from before timings were kept
    assert [activity.seconds_text(s) for s in (0.2, 36, 60, 120.4, 448)] == [
        "under 1 s", "36 s", "1 min", "2 min", "7 min 28 s"]
    assert activity.steps_text(timings) == "upload 6 min 2 s, LinkedIn processing 1 min 24 s, creating the post 2 s"


def test_an_ist_day_starts_at_midnight_ist():
    assert activity._ist_midnight_utc(date(2026, 12, 22)) == datetime(2026, 12, 21, 18, 30, tzinfo=timezone.utc)
