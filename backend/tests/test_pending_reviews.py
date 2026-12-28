"""Pending approval requests by role (app/pending_reviews.py), the Assistant's card for them (agent/tools/reviews.py)
and GET /reviews/pending."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from agent.loop import Person
from agent.tools import ToolContext, execute_tool
from agent_fakes import ADA, JOY, MIA, agent_db  # noqa: F401
from app.auth import CurrentUser, get_current_user
from app.db.models import ApprovalRequest, Post, PostVersion, SavedVideo, Topic, User, Video, VideoReview
from app.main import app
from app.pending_reviews import pending_for
from app.routers import reviews as reviews_router

DAN = Person(4, "Dan", "director")
SAM = Person(5, "Sam", "user")
NOW = datetime(2026, 12, 28, tzinfo=timezone.utc)


@pytest.fixture
def waiting(agent_db):  # noqa: F811
    """Joy's post waits for Marketing (v2, after v1 was sent back) and Mia's for the Director; Joy's video 7 waits for
    the Director, and Sam's video 8 for Marketing. The newest is video 8."""
    with agent_db() as s:
        s.add_all([User(id=p.id, email=f"{p.name.lower()}@x.example", name=p.name, role=p.role) for p in (DAN, SAM)])
        s.add_all([Topic(id=n, industry_id=1, topic_name=f"Topic {n}", caption="c", short_brief="b", source_type="blog",
                         source_link=f"https://b.example/{n}", score=7) for n in (1, 2)])
        s.flush()
        s.add_all([Post(id=11, industry_id=1, topic_id=1, owner_id=JOY.id), Post(id=12, industry_id=1, topic_id=2, owner_id=MIA.id)])
        s.add_all([Video(id=n, industry_id=1, video_id=f"V{n}", url=f"https://y.example/{n}", title=f"Video {n}",
                         description="", duration_seconds=60, channel="Microsoft") for n in (7, 8)])
        s.flush()
        s.add_all([PostVersion(post_id=11, platform_id=1, version_number=2, caption="Second try. " + "word " * 100),
                   PostVersion(post_id=12, platform_id=1, version_number=1, caption="Mia's words")])
        s.add_all([SavedVideo(id=70, video_id=7, status="ready", file_link="v7", saved_by_id=JOY.id),
                   SavedVideo(id=80, video_id=8, status="ready", file_link="v8", saved_by_id=SAM.id)])
        s.flush()

        def post(id_, post_id, version, stage, status, by, days):
            return ApprovalRequest(id=id_, post_id=post_id, platform_id=1, version_number=version, stage=stage,
                                   status=status, requested_by_id=by.id, requested_at=NOW - timedelta(days=days))

        def video(id_, saved, stage, status, by, days):
            return VideoReview(id=id_, saved_video_id=saved, stage=stage, status=status, caption=f"Caption {saved}",
                               requested_by_id=by.id, requested_at=NOW - timedelta(days=days))

        s.add_all([
            post(1, 11, 1, "marketing", "rejected", JOY, 9),
            post(2, 11, 2, "marketing", "pending", JOY, 4),
            post(3, 12, 1, "marketing", "approved", MIA, 6),
            post(4, 12, 1, "director", "pending", MIA, 3),
            video(1, 70, "marketing", "approved", JOY, 5),
            video(2, 70, "director", "pending", JOY, 2),
            video(3, 80, "marketing", "pending", SAM, 1),
        ])
    return agent_db


def seen(get_session, person) -> list[tuple]:
    with get_session() as s:
        return [(i["kind"], i["post_id"] or i["video_id"], i["for_me"]) for i in pending_for(s, person.id, person.role)]


@pytest.mark.parametrize(("person", "expected"), [
    (MIA, [("video", 8, True), ("post", 12, False), ("post", 11, True)]),  # Marketing's, and her own at the Director
    (DAN, [("video", 7, True), ("post", 12, True)]),
    (ADA, [("video", 8, True), ("video", 7, True), ("post", 12, True), ("post", 11, True)]),
    (JOY, [("video", 7, False), ("post", 11, False)]),  # only what she sent
    (SAM, [("video", 8, False)]),
])
def test_each_role_sees_its_own_requests_newest_first(waiting, person, expected):
    assert seen(waiting, person) == expected


def call(person, **args):
    ctx = ToolContext(conversation_id=1, user_id=person.id, user_name=person.name, user_role=person.role)
    out = execute_tool(ctx, {"id": "t", "name": "list_pending_requests", "input": args})
    return out, out.content[0]["text"]


def test_the_card_has_what_the_preview_needs_and_the_words_say_who_waits_for_whom(waiting):
    out, text = call(MIA)
    card = out.cards[0]
    assert (card["kind"], card["reviewer"], card["total"], out.summary) == ("reviews", True, 3, "3 pending requests")
    assert [i["for_me"] for i in card["items"]] == [True, True, False]  # what waits for them comes first
    post = card["items"][1]
    assert (post["post_id"], post["version_number"], post["platform"], post["title"]) == (11, 2, "LinkedIn", "Topic 1")
    assert post["caption"].startswith("Second try.") and len(post["caption"]) <= 221
    assert "Waiting for this person's review (2)" in text and "[post 12 version 1] Topic 2 · waits for the Director" in text
    assert "sent by Joy on 24 Dec 2026" in text and "can't approve" in text


def test_it_says_when_another_version_is_approved_already(waiting):
    assert [i["approve_blocked"] for i in call(ADA)[0].cards[0]["items"]] == [None] * 4
    with waiting() as s:
        s.add(PostVersion(post_id=11, platform_id=1, version_number=3, caption="Third", is_approved=True))
    items = {i["title"]: i["approve_blocked"] for i in call(ADA)[0].cards[0]["items"]}
    assert "Version 3 of this post is already approved" in items["Topic 1"] and "Send this version back" in items["Topic 1"]
    assert items["Topic 2"] is None


def test_only_posts_or_only_videos(waiting):
    assert [i["kind"] for i in call(ADA, only="videos")[0].cards[0]["items"]] == ["video", "video"]
    assert [i["kind"] for i in call(ADA, only="posts")[0].cards[0]["items"]] == ["post", "post"]


def test_someone_who_reviews_nothing_gets_only_their_own_and_no_word_about_approving(waiting):
    out, text = call(JOY)
    assert out.cards[0]["reviewer"] is False and "Waiting for this person's review" not in text
    assert "approve or send back" not in text


def test_nothing_waiting_shows_no_card(agent_db):  # noqa: F811
    out, text = call(JOY)
    assert not out.cards and out.summary == "Nothing is waiting" and "reviews nothing itself" in text
    assert "No posts or videos wait for this person's review" in call(DAN)[1]


def test_the_page_reads_what_still_waits_as_the_signed_in_person(waiting, monkeypatch):
    monkeypatch.setattr(reviews_router, "get_session", waiting)
    client = TestClient(app)
    assert client.get("/reviews/pending").status_code == 401
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=JOY.id, email="j@x.example", name="Joy", role="user")
    try:
        assert [i["request_id"] for i in client.get("/reviews/pending").json()] == [2, 2]
        with waiting() as s:
            s.get(ApprovalRequest, 2).status = "approved"
        assert [i["kind"] for i in client.get("/reviews/pending").json()] == ["video"]
    finally:
        app.dependency_overrides.clear()
