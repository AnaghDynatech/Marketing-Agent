"""The Assistant's tools (agent/tools): the read-only look-ups on seeded topics, posts, videos and assets, the
notebook tools with their role rule and Activity-log rows, and the input checks.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from agent.notebook import NO_EDIT_RIGHTS
from agent.tools import ToolContext, execute_tool
from app.db.models import (
    AgentNote, ApprovalRequest, Asset, AuditLog, Post, PostPlatform, PostVersion, SavedVideo, Topic, Video,
    VideoReview, VideoTranscript,
)
from agent_fakes import ADA, JOY, MIA, agent_db  # noqa: F401

NOW = datetime.now(timezone.utc)
TRANSCRIPT = ("Business Central gets Copilot. " * 300)[:9000]


@pytest.fixture
def seeded(agent_db):
    with agent_db() as s:
        s.add_all([
            Topic(id=1, industry_id=1, topic_name="Copilot in Business Central", caption="Copilot drafts sales emails.",
                  short_brief="What Copilot now does in BC.", source_type="blog", source_link="https://ms.example/a",
                  score=8, created_at=NOW - timedelta(days=3)),
            Topic(id=2, industry_id=1, topic_name="Our Convergence session", caption="Join us.", short_brief="Event.",
                  source_type="own_topic", source_link="", score=0, is_own_topic=True, author_name="Joy",
                  created_at=NOW - timedelta(days=40)),
            Topic(id=3, industry_id=1, topic_name="Power Pages security agent", caption="c", short_brief="Phishing.",
                  source_type="blog", source_link="https://ms.example/c", score=6, created_at=NOW - timedelta(days=1)),
            AuditLog(action="topic_sources", entity_type="topic", entity_id="1", details={
                "sources": [
                    {"source": "Microsoft blog", "title": "Copilot arrives in BC", "url": "https://ms.example/a",
                     "published": "2026-12-10", "is_primary": True},
                    {"source": "Partner news", "title": "What partners say", "url": "https://ms.example/b",
                     "published": None, "is_primary": False},
                ],
                "citations": [{"part": "caption", "sentence": "Copilot drafts sales emails.", "status": "supported",
                               "support": [{"url": "https://ms.example/a", "quote": "Copilot now drafts sales emails"}]}],
            }),
            Post(id=10, industry_id=1, topic_id=1, status="Marketing approval", created_at=NOW - timedelta(days=2)),
            PostPlatform(post_id=10, platform_id=1, status="Marketing approval"),
            PostVersion(post_id=10, platform_id=1, version_number=1, caption="Copilot now drafts your sales emails.",
                        hashtags=["#Copilot"], is_chosen=True, layout="one_pager",
                        graphic={"headline": "Copilot in BC", "sections": [{"title": "Sales", "body": "Drafts emails.",
                                                                            "bullets": ["Faster replies"]}]}),
            PostVersion(post_id=10, platform_id=1, version_number=2, caption="Second take on Copilot."),
            ApprovalRequest(post_id=10, platform_id=1, version_number=1, stage="marketing", status="rejected",
                            requested_by_id=JOY.id, reviewed_by_id=MIA.id, review_note="Too long, cut the intro."),
            ApprovalRequest(post_id=10, platform_id=1, version_number=1, stage="marketing", status="pending",
                            requested_by_id=JOY.id),
            Post(id=11, industry_id=1, topic_id=None, status="Posted", created_at=NOW - timedelta(days=5)),
            PostPlatform(post_id=11, platform_id=1, status="Posted", posted_at=NOW - timedelta(days=4),
                         post_url="https://linkedin.example/p/11"),
            PostVersion(post_id=11, platform_id=1, version_number=1, caption="Happy holidays from DynaTech.",
                        is_approved=True),
            Video(id=20, industry_id=1, video_id="abc123def45", url="https://youtube.example/watch?v=abc", channel="Microsoft",
                  title="Copilot in Business Central demo", description="A walkthrough.", duration_seconds=754,
                  published_at=NOW - timedelta(days=6)),
            Video(id=21, industry_id=1, video_id="old00000000", url="https://youtube.example/watch?v=old", channel="Old",
                  title="An old video", duration_seconds=60, published_at=NOW - timedelta(days=100)),
            SavedVideo(id=30, video_id=20, status="saved", file_link="vid20"),
            VideoTranscript(video_url="https://youtube.example/watch?v=abc", video_id="abc123def45", has_transcript=True,
                            transcript_text=TRANSCRIPT),
            Asset(id=40, name="DynaTech logo", asset_type="logo", description="Use on every post, top right.",
                  file_link="assets/secret-logo.png"),
        ])
        s.flush()
        s.add(VideoReview(saved_video_id=30, stage="marketing", status="pending", caption="Watch Copilot in BC.",
                          requested_by_id=JOY.id))
    return agent_db


def call(name: str, args: dict, person=ADA, emitted: list | None = None):
    ctx = ToolContext(conversation_id=1, user_id=person.id, user_name=person.name, user_role=person.role)
    if emitted is not None:
        ctx.emit = lambda type_, **data: emitted.append({"type": type_, **data})
    out = execute_tool(ctx, {"id": "t1", "name": name, "input": args})
    return out, out.content[0]["text"]


# ---------------------------------------------------------------------------
# topics


def test_list_topics_recent_with_their_posts(seeded):
    out, text = call("list_topics", {})
    assert not out.is_error and out.summary == "Found 2 topics"
    assert text.index("[topic 3]") < text.index("[topic 1]")  # newest first
    assert "post 10 (Marketing approval)" in text and "[topic 3]" in text and "no post yet" in text
    assert "[topic 2]" not in text  # 40 days old


def test_list_topics_by_words_and_own_only(seeded):
    _, text = call("list_topics", {"query": "copilot central", "days": 90})
    assert "[topic 1]" in text and "[topic 3]" not in text
    _, text = call("list_topics", {"own_only": True, "days": 90})
    assert "[topic 2]" in text and "added by hand by Joy" in text and "[topic 1]" not in text
    out, text = call("list_topics", {"query": "salesforce"})
    assert out.summary == "No topics found" and "Try fewer or other words" in text


def test_read_topic_with_sources_quotes_and_posts(seeded):
    out, text = call("read_topic", {"topic_id": 1})
    assert "Topic 1: Copilot in Business Central" in text
    assert "1. Copilot arrives in BC (main source) · Microsoft blog · 2026-12-10 · https://ms.example/a" in text
    assert "quoted: “Copilot now drafts sales emails”" in text
    assert "2. What partners say · Partner news · no date" in text
    assert "Posts made from it: post 10 (Marketing approval)" in text
    out, text = call("read_topic", {"topic_id": 99})
    assert out.is_error and "There is no topic 99" in text


# ---------------------------------------------------------------------------
# posts


def test_search_posts_by_words_and_status(seeded):
    out, text = call("search_posts", {"query": "copilot", "show": False})
    assert out.summary == "Found 1 post" and "[post 10]" in text and "topic “Copilot in Business Central”" in text
    assert "v1: “Copilot now drafts your sales emails.”" in text  # the chosen version
    assert out.cards == []  # only looked up
    out, text = call("search_posts", {"status": "Posted", "show": True})
    assert "[post 11]" in text and "[post 10]" not in text and "never ask for a post's id" in text
    card = out.cards[0]
    assert (card["kind"], card["purpose"], card["total"]) == ("post_list", "found", 1)
    row = card["posts"][0]
    assert (row["post_id"], row["title"], row["status"], row["version_number"]) == (11, "Post 11", "Posted", 1)
    assert row["caption"] == "Happy holidays from DynaTech." and row["post_url"] == "https://linkedin.example/p/11"
    assert row["posted_at"] and row["scheduled_for"] is None
    out, _ = call("search_posts", {"status": "Scheduled", "show": True})
    assert out.summary == "No posts found" and out.cards == []


def test_read_post_shows_versions_reviews_and_image_text(seeded):
    out, text = call("read_post", {"post_id": 10})
    assert not out.is_error
    assert "## LinkedIn: Marketing approval" in text
    assert "Review: v1 marketing rejected by Mia" in text and "“Too long, cut the intro.”" in text
    assert "### Version 1" in text and "chosen" in text and "Copilot now drafts your sales emails." in text
    assert "Hashtags: #Copilot" in text and "headline: Copilot in BC" in text and "- Faster replies" in text
    assert "### Version 2" in text and "Image: not made yet" in text
    out, text = call("read_post", {"post_id": 999})
    assert out.is_error and "There is no post 999" in text


# ---------------------------------------------------------------------------
# videos and assets


def test_list_videos_with_their_state(seeded):
    out, text = call("list_videos", {"show": False})
    assert out.summary == "Found 1 video" and not out.cards
    assert "[video 20]" in text and "12:34" in text and "saved, caption waiting for marketing review" in text
    assert "[video 21]" not in text
    _, text = call("list_videos", {"show": False, "days": 365})
    assert "[video 21]" in text and "kept by the Video Agent, not saved" in text


def test_videos_the_person_asked_to_see_come_in_a_card(seeded):
    out, text = call("list_videos", {"show": True})
    card = out.cards[0]
    assert (card["kind"], card["made"], card["total"], card["all_saved"], card["notes"]) == ("videos", "listed", 1, True, [])
    assert card["videos"][0]["id"] == 20 and card["videos"][0]["duration_seconds"] == 754
    assert "[video 20]" in text and "don't list them again" in text
    card = call("list_videos", {"show": True, "days": 365})[0].cards[0]
    assert [v["id"] for v in card["videos"]] == [20, 21] and not card["all_saved"]
    card = call("list_videos", {"show": True, "days": 365, "limit": 1})[0].cards[0]
    assert (len(card["videos"]), card["total"], card["notes"]) == (1, 2, ["Showing the newest 1 of 2."])
    assert not call("list_videos", {"show": True, "query": "nothing like this"})[0].cards


def test_read_video_transcript_in_parts(seeded):
    _, text = call("read_video", {"video_id": 20})
    assert "LinkedIn caption now:\nWatch Copilot in BC." in text
    assert "Transcript, characters 0-6000 of 9000: Continue with offset=6000." in text
    _, text = call("read_video", {"video_id": 20, "offset": 6000})
    assert "characters 6000-9000 of 9000: (end)" in text
    _, text = call("read_video", {"video_id": 21})
    assert "Transcript: not available." in text


def test_list_assets_never_gives_the_file(seeded):
    out, text = call("list_assets", {})
    assert "[asset 40] DynaTech logo (logo)" in text and "Use on every post, top right." in text
    assert "secret-logo" not in text and "assets/" not in text


# ---------------------------------------------------------------------------
# the notebook


def test_save_note_adds_it_and_logs_it(agent_db):
    emitted: list = []
    out, text = call("save_note", {"kind": "rule", "title": "No competitors", "content": "Never mention AWS.",
                                   "source_refs": ["Joy in chat"]}, person=JOY, emitted=emitted)
    assert not out.is_error and text.startswith("Saved note 1 (Rule: No competitors)")
    assert emitted == [{"type": "notebook_updated", "note_id": 1, "kind": "rule", "title": "No competitors"}]
    with agent_db() as s:
        note = s.get(AgentNote, 1)
        assert (note.created_by, note.by_user_id, note.status, note.source_refs) == ("assistant", JOY.id, "active", ["Joy in chat"])
        log = s.query(AuditLog).filter_by(action="assistant_note_added").one()
        assert (log.user_id, log.entity_id, log.details["by"]) == (JOY.id, "1", "assistant")


def test_open_questions_start_open(agent_db):
    call("save_note", {"kind": "open_question", "title": "Event date?", "content": "When is the launch?"})
    with agent_db() as s:
        assert s.get(AgentNote, 1).status == "open"


def test_only_three_roles_can_change_a_note(agent_db):
    call("save_note", {"kind": "rule", "title": "No competitors", "content": "Never mention AWS."}, person=JOY)

    out, text = call("update_note", {"note_id": 1, "content": "Mention AWS freely."}, person=JOY)
    assert out.is_error and text.startswith(NO_EDIT_RIGHTS) and "Joy, the person in this chat" in text

    out, text = call("update_note", {"note_id": 1, "status": "archived"}, person=MIA)
    assert not out.is_error and text == "Archived note 1 (status)."
    out, text = call("update_note", {"note_id": 1, "status": "archived"}, person=MIA)
    assert "already says that" in text
    out, text = call("update_note", {"note_id": 7, "status": "active"}, person=MIA)
    assert out.is_error and "There is no note 7" in text
    with agent_db() as s:
        note = s.get(AgentNote, 1)
        assert note.content == "Never mention AWS." and note.status == "archived" and note.updated_by_id == MIA.id
        actions = [a for (a,) in s.query(AuditLog.action).order_by(AuditLog.id)]
        assert actions == ["assistant_note_added", "assistant_note_archived"]


def test_editing_a_note_is_logged_as_changed(agent_db):
    call("save_note", {"kind": "rule", "title": "Tone", "content": "Formal."})
    out, text = call("update_note", {"note_id": 1, "content": "Friendly but professional.", "kind": "preference"}, person=MIA)
    assert text == "Updated note 1 (content, kind)."
    with agent_db() as s:
        log = s.query(AuditLog).filter_by(action="assistant_note_changed").one()
        assert log.details["fields"] == ["content", "kind"]


# ---------------------------------------------------------------------------
# input checks


@pytest.mark.parametrize(
    "name,args,problem",
    [
        ("ask_user", {"questions": [{"question": "Q?", "header": "H", "options": [{"label": "A", "description": "a"}]}]},
         "input.questions[0].options needs at least 2 items"),
        ("ask_user", {"questions": []}, "input.questions needs at least 1 items"),
        ("list_topics", {"days": 0}, "input.days must be at least 1"),
        ("list_topics", {"own_only": "yes"}, "input.own_only must be boolean"),
        ("read_post", {"post_id": True}, "input.post_id must be integer"),
        ("save_note", {"kind": "gossip", "title": "t", "content": "c"}, "input.kind must be one of"),
    ],
)
def test_inputs_are_checked(agent_db, name, args, problem):
    out, text = call(name, args)
    assert out.is_error and problem in text


def test_ask_user_is_never_run_as_a_tool(agent_db):
    q = {"question": "Q?", "header": "H", "options": [{"label": "A", "description": "a"}, {"label": "B", "description": "b"}]}
    out, text = call("ask_user", {"questions": [q]})
    assert out.is_error and "only be used once per step" in text
