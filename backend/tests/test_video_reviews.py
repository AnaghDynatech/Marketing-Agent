"""Saved videos' review before posting on LinkedIn (app/video_reviews.py, app/routers/video_reviews.py and the review
parts of app/routers/videos.py): send for approval, Marketing, then the Director, ready to post, posted; sent back with
a comment and sent again. Then, as for an approved post: scheduled (a reminder when it is due, app/scheduler.py) and
listed on the Approved page.

No real database, network, YouTube or model: an in-memory SQLite database stands in for Postgres, the model is a fake
and any network connection other than loopback fails the test.
"""
from __future__ import annotations

import contextlib
import json
import socket
from types import SimpleNamespace

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import scheduler, video_captions, video_reviews, video_saves
from app.auth import CurrentUser, get_current_user
from app.db.models import (
    AuditLog,
    Base,
    Industry,
    Notification,
    Platform,
    SavedVideo,
    User,
    Video,
    VideoReview,
    VideoTranscript,
)
from app.routers import video_reviews as reviews_router
from app.routers import videos as videos_router
from video_agent import caption as writer
from video_agent import transcripts

URL = "https://www.youtube.com/watch?v=AAAAAAAAAAA"
CAPTION = "Supplier confirmations in one workspace.\n\n#Dynamics365 #SupplyChain #Procurement"
WRITTEN = ("Late supplier confirmations should never decide which orders ship on time.\n\n"
           "See how supplier engagement in Dynamics 365 Supply Chain Management puts purchase orders and "
           "confirmations in one workspace, so buyers spot late ones early and act.\n\n"
           "\N{MOVIE CAMERA} Watch the video to see it in action.")

JOY, MIRA, DEV, ADA, SAM = 7, 8, 9, 10, 11  # user (saved the video), marketing_head, director, admin, user
ROLES = {JOY: "user", MIRA: "marketing_head", DEV: "director", ADA: "admin", SAM: "user"}
NAMES = {JOY: "Joydeep", MIRA: "Mira", DEV: "Dev", ADA: "Ada", SAM: "Sam"}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Any connection other than loopback (TestClient's own on Windows) fails the test."""
    real_connect = socket.socket.connect

    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"test tried to reach the network: {address!r}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)


@pytest.fixture
def db(monkeypatch):
    """An in-memory database: five people, two kept videos, one saved (30, by Joydeep) and one still saving (31).
    LinkedIn isn't set up here (whatever backend/.env says), so a due video only brings its reminder; posting from the
    app is tested in test_linkedin_video_publish.py."""
    for name in ("LINKEDIN_ACCESS_TOKEN", "LINKEDIN_CLIENT_ID", "LINKEDIN_CLIENT_SECRET", "LINKEDIN_ORGANIZATION_ID"):
        monkeypatch.delenv(name, raising=False)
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

    for module in (transcripts, video_captions, video_saves, videos_router, reviews_router, scheduler):
        monkeypatch.setattr(module, "get_session", get_session)
    monkeypatch.setattr(video_captions, "_locks", {})
    monkeypatch.setattr(video_saves, "poster_link", lambda saved_id, file_link, duration: f"/poster/{saved_id}")
    with get_session() as s:
        s.add_all([Industry(id=1, name="IT"), Platform(id=1, name="LinkedIn", is_enabled=True, tone_rules={})])
        s.add_all([User(id=uid, email=f"{NAMES[uid].lower()}@example.com", name=NAMES[uid], role=role)
                   for uid, role in ROLES.items()])
        s.add_all([
            Video(id=5, industry_id=1, video_id="AAAAAAAAAAA", url=URL, title="Supplier Engagement in Dynamics 365",
                  description="Send purchase orders to suppliers.", duration_seconds=74, channel="Microsoft Dynamics 365"),
            Video(id=6, industry_id=1, video_id="BBBBBBBBBBB", url="https://www.youtube.com/watch?v=BBBBBBBBBBB",
                  title="Fabric in 60 seconds", description="Fabric.", duration_seconds=60, channel="Microsoft Fabric"),
        ])
        s.flush()
        s.add_all([SavedVideo(id=30, video_id=5, status="ready", file_link="x.mp4", file_size=1000, saved_by_id=JOY),
                   SavedVideo(id=31, video_id=6, status="saving", file_link="y", saved_by_id=SAM)])
        s.add(VideoTranscript(video_url=URL, video_id="AAAAAAAAAAA", has_transcript=True,
                              transcript_text="Buyers see supplier confirmations in one workspace.", transcript_language="en"))
    return get_session


class FakeLLM:
    """Stands in for the Content Agent's model: always answers WRITTEN with three hashtags."""

    def __init__(self):
        self.calls = 0

    def _call_with_fallback(self, build_kwargs):
        build_kwargs("content-model")
        self.calls += 1
        call = SimpleNamespace(type="function_call", name=writer.TOOL_NAME, arguments=json.dumps(
            {"caption": WRITTEN, "hashtags": ["Dynamics365", "SupplyChain", "Procurement"]}))
        return SimpleNamespace(output=[call])


@pytest.fixture
def llm(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setattr(video_captions, "ContentLLM", lambda _config: fake)
    monkeypatch.setattr(video_captions, "load_content_config", lambda: SimpleNamespace(azure=None))
    return fake


@pytest.fixture
def api(db):
    """`api(user_id)`: a client signed in as that person."""
    app = FastAPI()
    app.include_router(videos_router.router)
    app.include_router(reviews_router.router)
    client = TestClient(app)

    def as_user(user_id: int) -> TestClient:
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            user_id, f"{NAMES[user_id].lower()}@example.com", NAMES[user_id], ROLES[user_id])
        return client

    return as_user


def _notes(db, user_id: int) -> list[tuple[str, str, str]]:
    with db() as s:
        return [(n.type, n.message, n.link) for n in
                s.query(Notification).filter_by(user_id=user_id).order_by(Notification.id)]


def _rows(db) -> list[tuple]:
    with db() as s:
        return [(r.stage, r.status, r.requested_by_id, r.reviewed_by_id) for r in
                s.query(VideoReview).order_by(VideoReview.id)]


def _send(api, who=JOY, caption=CAPTION):
    return api(who).post("/videos/saved/30/submit-for-review", json={"caption": caption})


def _pending_id(api, who: int) -> int:
    rows = api(who).get("/videos/reviews").json()
    assert len(rows) == 1
    return rows[0]["id"]


# ------------------------------------------------------------------------------------------- the stage rules

def test_where_a_saved_video_is_follows_its_newest_review():
    def row(stage, status):
        return VideoReview(stage=stage, status=status)

    stage = video_reviews.review_stage
    assert stage(False, None) == "draft"
    assert stage(False, row("marketing", "pending")) == "marketing_review"
    assert stage(False, row("director", "pending")) == "director_review"
    assert stage(False, row("director", "approved")) == "ready_to_post"
    assert stage(False, row("marketing", "rejected")) == stage(False, row("director", "rejected")) == "draft"
    assert stage(True, row("director", "approved")) == stage(True, None) == "posted"
    assert stage(False, row("director", "approved"), scheduled=True) == "scheduled"
    assert stage(True, row("director", "approved"), scheduled=True) == "posted"
    assert video_reviews.saved_state("ready", "scheduled") == "scheduled"
    assert video_reviews.caption_lock("scheduled") == video_reviews.caption_lock("ready_to_post")
    assert video_reviews.changes_requested("draft", row("director", "rejected")) is True
    assert video_reviews.changes_requested("draft", None) is False
    assert [video_reviews.saved_state(s, "marketing_review") for s in ("ready", "saving", "failed")] == [
        "in_review", "saving", "failed"]
    assert video_reviews.caption_lock("draft") is None
    assert "in Director review" in video_reviews.caption_lock("director_review")


# ----------------------------------------------------------------------------------------- the whole flow

def test_send_then_marketing_then_director_then_post(api, db):
    sent = _send(api)
    assert sent.status_code == 200
    assert sent.json()["stage"] == "marketing_review" and sent.json()["caption"]["text"] == CAPTION
    assert _rows(db) == [("marketing", "pending", JOY, None)]
    # Every Marketing Head and Admin hears about it, the sender doesn't; a Director doesn't yet.
    for who in (MIRA, ADA):
        assert _notes(db, who) == [("review_requested", 'Joydeep sent the video "Supplier Engagement in Dynamics 365" '
                                    "for Marketing review.", "/video-approvals")]
    assert _notes(db, JOY) == _notes(db, DEV) == []

    approved = api(MIRA).post(f"/videos/reviews/{_pending_id(api, MIRA)}/approve")
    assert approved.status_code == 200 and approved.json()["stage"] == "director_review"
    assert _rows(db) == [("marketing", "approved", JOY, MIRA), ("director", "pending", JOY, None)]
    assert _notes(db, DEV)[-1][:2] == ("review_requested", 'Marketing approved the video "Supplier Engagement in '
                                       'Dynamics 365". It needs the Director\'s approval.')
    assert _notes(db, JOY)[-1] == ("review_progress", 'Marketing approved the video "Supplier Engagement in Dynamics '
                                   '365". It is now with the Director.', "/saved-videos?open=30")
    assert api(MIRA).get("/videos/reviews").json() == []  # nothing left for Marketing

    director_row = api(DEV).get("/videos/reviews").json()[0]
    assert (director_row["stage"], director_row["caption"], director_row["saved_by"]) == ("director", CAPTION, "Joydeep")
    assert director_row["poster_url"] == "/poster/30"
    done = api(DEV).post(f"/videos/reviews/{director_row['id']}/approve")
    assert done.json()["stage"] == "ready_to_post" and done.json()["caption_locked"]
    assert _notes(db, JOY)[-1][0] == "review_approved"

    items = api(SAM).get("/videos/saved").json()["items"]
    saved = next(i for i in items if i["id"] == 5)["saved"]
    assert (saved["review_stage"], saved["changes_requested"]) == ("ready_to_post", False)

    posted = api(SAM).post("/videos/saved/30/mark-posted", json={"post_url": "https://www.linkedin.com/feed/update/1"})
    assert posted.status_code == 200 and posted.json()["saved"]["review_stage"] == "posted"
    with db() as s:
        details = s.query(AuditLog).filter_by(action="mark_video_posted").one().details
        actions = [a for (a,) in s.query(AuditLog.action).order_by(AuditLog.id)]
    assert details["caption"] == CAPTION and details["post_url"].startswith("https://www.linkedin.com/")
    assert actions == ["submit_video_for_review", "approve_video_marketing", "approve_video_director",
                       "mark_video_posted"]


def test_an_admin_can_review_at_both_stages(api, db):
    _send(api)
    api(ADA).post(f"/videos/reviews/{_pending_id(api, ADA)}/approve")
    assert api(ADA).post(f"/videos/reviews/{_pending_id(api, ADA)}/approve").json()["stage"] == "ready_to_post"


def test_sent_back_with_a_comment_then_sent_again_starts_at_marketing(api, db):
    _send(api)
    review_id = _pending_id(api, MIRA)
    no_comment = api(MIRA).post(f"/videos/reviews/{review_id}/reject", json={"note": "   "})
    assert no_comment.status_code == 400 and no_comment.json()["detail"] == (
        "Add a comment so the creator knows what to change.")
    too_long = api(MIRA).post(f"/videos/reviews/{review_id}/reject", json={"note": "x" * 501})
    assert too_long.status_code == 400

    back = api(MIRA).post(f"/videos/reviews/{review_id}/reject", json={"note": "Name the product in the first line."})
    assert back.status_code == 200
    summary = back.json()
    assert (summary["stage"], summary["changes_requested"]) == ("draft", True)
    assert summary["comment"] == {"note": "Name the product in the first line.", "stage": "marketing", "by": "Mira",
                                  "at": summary["comment"]["at"]}
    assert summary["caption"]["text"] == CAPTION and summary["caption"]["source"] == "sent"
    assert _notes(db, JOY)[-1] == ("review_changes_requested", 'Marketing asked for changes to the video "Supplier '
                                   'Engagement in Dynamics 365": Name the product in the first line.',
                                   "/saved-videos?open=30")
    saved = api(JOY).get("/videos/saved?state=draft").json()["items"][0]["saved"]
    assert (saved["review_stage"], saved["changes_requested"]) == ("draft", True)

    again = _send(api, caption="Dynamics 365: " + CAPTION)
    assert again.json()["stage"] == "marketing_review" and again.json()["changes_requested"] is False
    assert _rows(db)[-1] == ("marketing", "pending", JOY, None)
    assert [h["status"] for h in again.json()["history"]] == ["pending", "rejected"]  # newest first


def test_the_reviewers_see_which_words_arent_from_the_video(api, db):
    mark = {"text": "Join us on 15 March", "why": "Given in the request."}
    with db() as s:
        s.add(AuditLog(user_id=JOY, action=video_captions.ACTION, entity_type="video", entity_id="5", details={
            "caption": "x", "hashtags": [], "not_in_video": [mark, {"text": "gone from the text", "why": "y"}]}))
        s.add(AuditLog(user_id=JOY, action=video_captions.ACTION, entity_type="video", entity_id="6", details={
            "caption": "x", "hashtags": [], "not_in_video": [{"text": "15 March", "why": "another video's"}]}))
    _send(api, caption=CAPTION + " Join us on 15 March.")
    assert api(MIRA).get("/videos/reviews").json()[0]["not_in_video"] == [mark]
    api(MIRA).post(f"/videos/reviews/{_pending_id(api, MIRA)}/approve")
    assert api(DEV).get("/videos/reviews").json()[0]["not_in_video"] == [mark]  # the Director sees it too


def test_the_director_can_send_it_back_too(api, db):
    _send(api)
    api(MIRA).post(f"/videos/reviews/{_pending_id(api, MIRA)}/approve")
    back = api(DEV).post(f"/videos/reviews/{_pending_id(api, DEV)}/reject", json={"note": "Shorter, please."})
    assert back.json()["comment"]["stage"] == "director" and back.json()["stage"] == "draft"
    assert _notes(db, JOY)[-1][1].startswith('The Director asked for changes to the video "Supplier Engagement')


# ---------------------------------------------------------------------------------------- who may do what

def test_a_reviewer_can_approve_a_video_they_saved_and_isnt_told_of_their_own_approval(api, db):
    with db() as s:
        s.get(SavedVideo, 30).saved_by_id = MIRA  # a Marketing Head saved it; Sam sends it
    _send(api, who=SAM)
    assert [n[0] for n in _notes(db, MIRA)] == ["review_requested"]  # asked to review it, like any other
    assert api(MIRA).post(f"/videos/reviews/{_pending_id(api, MIRA)}/approve").status_code == 200
    assert len(_notes(db, MIRA)) == 1 and _notes(db, SAM)[-1][0] == "review_progress"


def test_an_admin_can_send_a_video_and_approve_it_at_both_stages(api, db):
    _send(api, who=ADA)
    api(ADA).post(f"/videos/reviews/{_pending_id(api, ADA)}/approve")
    done = api(ADA).post(f"/videos/reviews/{_pending_id(api, ADA)}/approve")
    assert done.json()["stage"] == "ready_to_post"
    assert _rows(db) == [("marketing", "approved", ADA, ADA), ("director", "approved", ADA, ADA)]  # on record
    assert _notes(db, ADA) == []


def test_a_director_who_sent_a_video_is_asked_once_to_review_it(api, db):
    _send(api, who=DEV)
    api(MIRA).post(f"/videos/reviews/{_pending_id(api, MIRA)}/approve")
    assert [n[0] for n in _notes(db, DEV)] == ["review_requested"]
    assert api(DEV).post(f"/videos/reviews/{_pending_id(api, DEV)}/approve").json()["stage"] == "ready_to_post"


def test_a_user_cant_see_or_act_on_reviews_and_each_role_sees_its_own_stage(api, db):
    _send(api)
    review_id = _pending_id(api, MIRA)
    assert api(SAM).get("/videos/reviews").status_code == 403
    assert api(SAM).post(f"/videos/reviews/{review_id}/approve").status_code == 403
    assert api(DEV).get("/videos/reviews").json() == []  # a Director sees only the Director stage
    assert api(DEV).get("/videos/reviews?stage=marketing").status_code == 403
    wrong_stage = api(DEV).post(f"/videos/reviews/{review_id}/approve")
    assert wrong_stage.status_code == 403 and "Only a Marketing Head or an Admin" in wrong_stage.json()["detail"]
    assert len(api(ADA).get("/videos/reviews?stage=marketing").json()) == 1


def test_a_review_is_decided_once(api, db):
    _send(api)
    review_id = _pending_id(api, MIRA)
    api(MIRA).post(f"/videos/reviews/{review_id}/approve")
    again = api(ADA).post(f"/videos/reviews/{review_id}/reject", json={"note": "Too late"})
    assert again.status_code == 409 and "already approved" in again.json()["detail"]
    assert api(MIRA).post("/videos/reviews/999/approve").status_code == 404


# ------------------------------------------------------------------------------------- what can be sent when

def test_a_caption_is_needed_and_fits_linkedin(api):
    assert _send(api, caption="  ").status_code == 400
    too_long = _send(api, caption="x" * 3001)
    assert too_long.status_code == 400 and "3,000 characters" in too_long.json()["detail"]


def test_only_a_saved_draft_can_be_sent(api, db):
    saving = api(SAM).post("/videos/saved/31/submit-for-review", json={"caption": CAPTION})
    assert saving.status_code == 409 and "still saving" in saving.json()["detail"]
    assert api(JOY).post("/videos/saved/999/submit-for-review", json={"caption": CAPTION}).status_code == 404
    _send(api)
    twice = _send(api)
    assert twice.status_code == 409 and twice.json()["detail"] == "This video is in Marketing review."
    with db() as s:
        s.get(SavedVideo, 30).posted_at = s.get(SavedVideo, 30).saved_at
    assert "already posted" in _send(api).json()["detail"]


def test_a_video_is_marked_posted_only_after_the_director_approved(api):
    early = api(JOY).post("/videos/saved/30/mark-posted", json={})
    assert early.status_code == 409 and "once the Director approves its caption" in early.json()["detail"]
    _send(api)
    assert api(JOY).post("/videos/saved/30/mark-posted", json={}).status_code == 409
    api(MIRA).post(f"/videos/reviews/{_pending_id(api, MIRA)}/approve")
    assert api(JOY).post("/videos/saved/30/mark-posted", json={}).status_code == 409
    api(DEV).post(f"/videos/reviews/{_pending_id(api, DEV)}/approve")
    assert api(JOY).post("/videos/saved/30/mark-posted", json={}).status_code == 200


# --------------------------------------------------------------------------------- the caption in the Preview

def test_generate_caption_then_send_it_and_it_is_locked_while_in_review(api, db, llm):
    assert api(JOY).get("/videos/saved/30/review").json()["caption"] is None
    written = api(JOY).post("/videos/saved/30/caption")
    assert written.status_code == 200 and written.json()["fresh"] is True
    shown = api(JOY).get("/videos/saved/30/review").json()
    assert shown["caption"]["source"] == "ai" and shown["caption"]["from"] == "transcript"
    assert shown["caption"]["text"].startswith("Late supplier confirmations should never")
    assert "send it for approval" in shown["caption"]["note"]

    _send(api, caption="My edited caption #Dynamics365")
    locked = api(JOY).post("/videos/saved/30/caption?rewrite=true")
    assert locked.status_code == 409 and "in Marketing review" in locked.json()["detail"]
    assert llm.calls == 1
    assert api(JOY).get("/videos/saved/30/review").json()["caption"]["text"] == "My edited caption #Dynamics365"


def test_write_again_after_changes_were_requested_replaces_the_caption_that_was_sent(api, db, llm):
    api(JOY).post("/videos/saved/30/caption")
    _send(api, caption="Sent version")
    api(MIRA).post(f"/videos/reviews/{_pending_id(api, MIRA)}/reject", json={"note": "Try again"})
    assert api(JOY).get("/videos/saved/30/review").json()["caption"]["text"] == "Sent version"

    again = api(JOY).post("/videos/saved/30/caption?rewrite=true")
    assert again.status_code == 200 and llm.calls == 2
    shown = api(JOY).get("/videos/saved/30/review").json()
    assert shown["caption"]["source"] == "ai" and shown["changes_requested"] is True
    assert shown["comment"]["note"] == "Try again"  # the comment stays until the video is sent again


# --------------------------------------------------------------------------------------- the Saved videos page

def test_the_saved_list_filters_and_counts_by_review_stage(api, db):
    def page(state=None):
        answer = api(JOY).get("/videos/saved" + (f"?state={state}" if state else "")).json()
        return [i["id"] for i in answer["items"]], answer["summary"]

    ids, summary = page()
    assert sorted(ids) == [5, 6]
    assert {k: summary[k] for k in ("draft", "in_review", "ready_to_post", "posted", "saving", "failed")} == {
        "draft": 1, "in_review": 0, "ready_to_post": 0, "posted": 0, "saving": 1, "failed": 0}
    assert page("draft")[0] == [5] and page("saving")[0] == [6] and page("in_review")[0] == []

    _send(api)
    assert page("in_review")[0] == [5] and page("draft")[0] == [] and page()[1]["in_review"] == 1
    api(MIRA).post(f"/videos/reviews/{_pending_id(api, MIRA)}/approve")
    assert page("in_review")[0] == [5]
    api(DEV).post(f"/videos/reviews/{_pending_id(api, DEV)}/approve")
    assert page("ready_to_post")[0] == [5] and page("in_review")[0] == [] and page()[1]["ready_to_post"] == 1
    api(JOY).post("/videos/saved/30/mark-posted", json={})
    assert page("posted")[0] == [5] and page("ready_to_post")[0] == [] and page()[1]["posted"] == 1
    assert api(JOY).get("/videos/saved?state=ready").status_code == 422  # the old filter name is gone


def test_deleting_a_saved_video_deletes_its_reviews(api, db, monkeypatch):
    monkeypatch.setattr(video_saves, "remove_files", lambda link: None)
    _send(api)
    assert api(JOY).delete("/videos/saved/30").status_code == 204
    assert _rows(db) == []
    assert api(MIRA).get("/videos/reviews").json() == []


def test_a_saved_video_is_looked_up_by_its_saved_id_for_a_notifications_link(api):
    found = api(JOY).get("/videos/lookup?saved_ids=30").json()["items"]
    assert [(v["id"], v["saved"]["id"], v["saved"]["review_stage"]) for v in found] == [(5, 30, "draft")]
    assert [v["id"] for v in api(JOY).get("/videos/lookup?ids=6").json()["items"]] == [6]
    assert api(JOY).get("/videos/lookup?saved_ids=999").json()["items"] == []


# ------------------------------------------------------------------- scheduling and the Approved page, as for posts

LATER = "2099-01-05 10:00"  # IST
LATER_UTC = "2099-01-05T04:30:00"  # SQLite drops the "+00:00" Postgres keeps


def _approved(api) -> None:
    _send(api)
    api(MIRA).post(f"/videos/reviews/{_pending_id(api, MIRA)}/approve")
    api(DEV).post(f"/videos/reviews/{_pending_id(api, DEV)}/approve")


def _schedule(api, who=SAM, when=LATER):
    return api(who).post("/videos/saved/30/schedule", json={"scheduled_at_ist": when})


def test_an_approved_video_is_scheduled_its_time_changed_and_the_schedule_removed(api, db):
    early = _schedule(api)
    assert early.status_code == 409 and early.json()["detail"] == (
        "This video can be scheduled once the Director approves its caption. Send it for approval from its Preview.")
    _approved(api)
    assert _schedule(api, when="2020-01-01 10:00").json()["detail"] == "Pick a time in the future."
    assert _schedule(api, when="next week").status_code == 400

    scheduled = _schedule(api)
    assert scheduled.status_code == 200
    saved = scheduled.json()["saved"]
    assert (saved["review_stage"], saved["scheduled_for"][:19], saved["scheduled_by"]) == ("scheduled", LATER_UTC, "Sam")
    review = api(JOY).get("/videos/saved/30/review").json()
    assert (review["stage"], review["scheduled_for"][:19], review["scheduled_by"]) == ("scheduled", LATER_UTC, "Sam")
    assert review["caption_locked"] and review["caption"]["text"] == CAPTION
    assert api(JOY).post("/videos/saved/30/caption").status_code == 409
    assert "approved and scheduled" in _send(api).json()["detail"]

    listed = api(JOY).get("/videos/saved?state=scheduled").json()
    assert [i["id"] for i in listed["items"]] == [5] and listed["summary"]["scheduled"] == 1
    assert listed["summary"]["ready_to_post"] == 0 and api(JOY).get("/videos/saved?state=ready_to_post").json()["items"] == []

    moved = _schedule(api, who=JOY, when="2099-01-06 09:15")
    assert (moved.json()["saved"]["scheduled_for"][:19], moved.json()["saved"]["scheduled_by"]) == (
        "2099-01-06T03:45:00", "Joydeep")
    removed = api(JOY).post("/videos/saved/30/unschedule")
    assert removed.status_code == 200
    assert (removed.json()["saved"]["review_stage"], removed.json()["saved"]["scheduled_for"]) == ("ready_to_post", None)
    assert api(JOY).post("/videos/saved/30/unschedule").json()["detail"] == "This video isn't scheduled."
    with db() as s:
        actions = [a for (a,) in s.query(AuditLog.action).filter(AuditLog.action.like("%schedule%")).order_by(AuditLog.id)]
        assert s.get(SavedVideo, 30).scheduled_by_id is None
    assert actions == ["schedule_video", "schedule_video", "unschedule_video"]


def test_a_scheduled_video_is_posted_and_whoever_saved_it_hears_of_it(api, db):
    _approved(api)
    _schedule(api)
    posted = api(SAM).post("/videos/saved/30/mark-posted", json={})
    assert posted.status_code == 200
    assert (posted.json()["saved"]["review_stage"], posted.json()["saved"]["scheduled_for"]) == ("posted", None)
    assert _notes(db, JOY)[-1] == ("post_posted", 'Sam posted the video "Supplier Engagement in Dynamics 365" on '
                                   "LinkedIn.", "/saved-videos?open=30")
    assert [n for n in _notes(db, SAM) if n[0] == "post_posted"] == []  # not the one who posted it
    assert _schedule(api).json()["detail"] == "This video is already marked as posted."
    assert api(SAM).post("/videos/saved/30/unschedule").status_code == 409
    with db() as s:
        details = s.query(AuditLog).filter_by(action="mark_video_posted").one().details
    assert details["scheduled_for_utc"][:19] == LATER_UTC


def test_a_due_video_reminds_whoever_scheduled_and_saved_it_once(api, db):
    _approved(api)
    _schedule(api)
    before = datetime(2099, 1, 5, 4, 29, tzinfo=timezone.utc)
    due = datetime(2099, 1, 5, 4, 31, tzinfo=timezone.utc)
    assert scheduler.notify_due_videos(now=before) == 0
    assert scheduler.notify_due_videos(now=due) == 1
    reminder = ("post_due", 'The video "Supplier Engagement in Dynamics 365" is due on LinkedIn. It was scheduled for '
                "5 Jan 2099, 10:00 IST.", "/saved-videos?open=30")
    assert _notes(db, SAM)[-1] == _notes(db, JOY)[-1] == reminder
    assert scheduler.notify_due_videos(now=due) == 0  # once

    _schedule(api, when="2099-01-05 11:00")  # a new time: a new reminder
    assert scheduler.notify_due_videos(now=datetime(2099, 1, 5, 5, 31, tzinfo=timezone.utc)) == 1
    _schedule(api, when="2099-01-05 12:00")
    api(JOY).post("/videos/saved/30/mark-posted", json={})
    assert scheduler.notify_due_videos(now=datetime(2099, 1, 6, tzinfo=timezone.utc)) == 0  # posted: no reminder


def test_the_approved_page_lists_approved_videos_with_their_approved_caption(api, db):
    assert api(SAM).get("/videos/approved").json() == []
    _send(api)
    assert api(SAM).get("/videos/approved").json() == []  # in review
    api(MIRA).post(f"/videos/reviews/{_pending_id(api, MIRA)}/reject", json={"note": "Shorter, please."})
    assert api(SAM).get("/videos/approved").json() == []  # sent back
    _approved(api)

    [item] = api(SAM).get("/videos/approved?industry=IT").json()
    assert (item["id"], item["title"], item["saved"]["id"], item["saved"]["review_stage"]) == (
        5, "Supplier Engagement in Dynamics 365", 30, "ready_to_post")
    approval = item["approval"]
    assert (approval["caption"], approval["sent_by"], approval["approved_by"]) == (CAPTION, "Joydeep", "Dev")
    assert approval["approved_at"]
    assert api(SAM).get("/videos/approved?industry=Healthcare").json() == []

    _schedule(api)
    assert api(SAM).get("/videos/approved").json()[0]["saved"]["review_stage"] == "scheduled"
    api(SAM).post("/videos/saved/30/mark-posted", json={})
    assert api(SAM).get("/videos/approved").json()[0]["saved"]["review_stage"] == "posted"  # posted ones stay listed
