"""Two minutes after a time set in a chat, the Assistant says there whether the post or video went out
(agent/schedule_check.py): once, in the right chat, from the app's own records, and never in the middle of a reply."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from agent import schedule_check
from agent.context import load_state, path_to_chat
from agent.llm.fake import text_response
from agent.runs import run_manager
from app import scheduler
from app.db.models import (
    AgentConversation, AgentMessage, AuditLog, Notification, Post, PostAttempt, PostPlatform, SavedVideo, Topic, Video,
    VideoPostAttempt,
)
from agent_fakes import ADA, JOY, agent_db, messages, new_chat, turn, use_model  # noqa: F401

NOW = datetime(2026, 12, 28, 13, 28, 30, tzinfo=timezone.utc)
AT = datetime(2026, 12, 28, 13, 26, tzinfo=timezone.utc)  # 18:56 IST
URL = "https://www.linkedin.com/feed/update/urn:li:share:1/"


@pytest.fixture
def chat(agent_db):  # noqa: F811
    """Post 80 and video 5, scheduled from Joy's chat for 18:56 IST."""
    schedule_check._settled.clear()
    chat = new_chat(agent_db, JOY)
    with agent_db() as s:
        s.add_all([
            Topic(id=1, industry_id=1, rank=1, topic_name="Preview features", caption="c", short_brief="b",
                  source_type="blog", source_link="https://s.example/1", score=80),
            Post(id=80, industry_id=1, topic_id=1, status="Scheduled"),
            PostPlatform(id=1, post_id=80, platform_id=1, status="Scheduled", scheduled_for=AT, scheduled_by_id=JOY.id,
                         due_notified_at=AT + timedelta(seconds=30)),
            Video(id=5, industry_id=1, video_id="v5", url="https://y.example/5", channel="Microsoft", title="Copilot demo",
                  duration_seconds=90),
            SavedVideo(id=9, video_id=5, status="ready", file_link="f"),
        ])
    scheduled(agent_db, "post", 80, {"via": "assistant", "chat_id": chat})
    use_model(text_response("Scheduled."))
    turn(chat, JOY, text="Schedule post 80 for 18:56")
    return chat


def scheduled(db, kind: str, id_: int, details: dict) -> None:
    with db() as s:
        s.add(AuditLog(user_id=JOY.id, action=f"schedule_{kind}", entity_type=kind, entity_id=str(id_), details=details))


def change(db, model, id_: int, **fields) -> None:
    with db() as s:
        row = s.get(model, id_)
        for name, value in fields.items():
            setattr(row, name, value)


def last(db, chat: int) -> AgentMessage:
    return messages(db, chat)[-1]


def test_a_post_that_went_out_is_told_once(agent_db, chat):  # noqa: F811
    change(agent_db, PostPlatform, 1, status="Posted", posted_at=AT + timedelta(seconds=48), post_url=URL)
    assert schedule_check.tell_in_chats(AT + timedelta(seconds=119)) == 0  # two minutes, not sooner
    assert schedule_check.tell_in_chats(NOW) == 1
    told = last(agent_db, chat)
    assert told.role == "assistant" and told.content[0]["text"] == (
        "I checked: post 80 (“Preview features”) is on LinkedIn. It was posted at 18:56 IST, as scheduled. "
        f"[View it on LinkedIn]({URL})"
    )
    assert told.meta["schedule_check"] == {"kind": "post", "id": 80, "scheduled_for": AT.isoformat()}
    assert schedule_check.tell_in_chats(NOW + timedelta(minutes=1)) == 0
    schedule_check._settled.clear()  # the app restarted
    assert schedule_check.tell_in_chats(NOW + timedelta(minutes=2)) == 0

    with agent_db() as s:  # it is part of the chat: the page shows it and the model reads it with the next message
        conv = s.get(AgentConversation, chat)
        assert conv.current_leaf_id == told.id
        said = path_to_chat(load_state(s, conv).path)[-1]
    assert (said.role, said.content[0]["text"][:10]) == ("assistant", "I checked:")
    model = use_model(text_response("Yes, it is."))
    turn(chat, JOY, text="status?")
    assert "I checked: post 80" in str([m.content for m in model.calls[0]["messages"]])


def test_a_post_that_did_not_go_out_is_told_with_the_reason(agent_db, chat):  # noqa: F811
    with agent_db() as s:
        s.add(PostAttempt(post_platform_id=1, state="Rejected", attempted_at=AT + timedelta(seconds=31)))
        s.add(Notification(user_id=JOY.id, type="post_due", created_at=AT + timedelta(seconds=40), message=(
            scheduler.due_message("Preview features", "LinkedIn", AT)
            + " The app couldn't post it by itself. The LinkedIn token has expired.")))
    assert schedule_check.tell_in_chats(NOW) == 1
    text = last(agent_db, chat).content[0]["text"]
    assert "is **not on LinkedIn**" in text and "Monday, 28 Dec 2026 at 18:56 IST" in text
    assert "The app couldn't post it by itself. The LinkedIn token has expired. To post it now, say" in text


def test_one_linkedin_did_not_confirm_is_not_called_missing(agent_db, chat):  # noqa: F811
    with agent_db() as s:
        s.add(PostAttempt(post_platform_id=1, state="Unknown", attempted_at=AT + timedelta(seconds=31)))
    assert schedule_check.tell_in_chats(NOW) == 1
    text = last(agent_db, chat).content[0]["text"]
    assert "may or may not be there" in text and "not on LinkedIn" not in text


def test_it_waits_while_it_is_being_posted_and_does_not_wait_forever(agent_db, chat):  # noqa: F811
    with agent_db() as s:
        s.add(PostAttempt(id=3, post_platform_id=1, state="Sending", attempted_at=datetime.now(timezone.utc)))
    change(agent_db, PostPlatform, 1, scheduled_for=datetime.now(timezone.utc) - timedelta(minutes=3))
    assert schedule_check.tell_in_chats() == 0
    with agent_db() as s:
        s.delete(s.get(PostAttempt, 3))
    change(agent_db, PostPlatform, 1, scheduled_for=AT)
    assert schedule_check.tell_in_chats(NOW) == 0  # taken up, no result yet
    assert schedule_check.tell_in_chats(NOW + timedelta(minutes=15)) == 1
    assert "no record of how it ended" in last(agent_db, chat).content[0]["text"]


def test_it_waits_for_a_reply_or_an_open_question(agent_db, chat):  # noqa: F811
    change(agent_db, PostPlatform, 1, status="Posted", posted_at=AT + timedelta(seconds=48))
    run_manager.active[chat] = 999
    run_manager.runs[999] = type("H", (), {"done": False, "id": 999})()
    assert schedule_check.tell_in_chats(NOW) == 0
    run_manager.runs.clear()
    run_manager.active.clear()
    leaf = last(agent_db, chat).id
    change(agent_db, AgentMessage, leaf, status="pending")
    assert schedule_check.tell_in_chats(NOW) == 0
    change(agent_db, AgentMessage, leaf, status="complete")
    assert schedule_check.tell_in_chats(NOW) == 1


@pytest.mark.parametrize("case", ["on a page", "changed on a page", "chat deleted", "posted early", "days ago", "cancelled"])
def test_nothing_is_said_when_there_is_nobody_or_nothing_to_tell(agent_db, chat, case):  # noqa: F811
    change(agent_db, PostPlatform, 1, status="Posted", posted_at=AT + timedelta(seconds=48))
    now = NOW
    if case == "on a page":
        with agent_db() as s:
            s.query(AuditLog).update({AuditLog.details: {}})
    elif case == "changed on a page":
        scheduled(agent_db, "post", 80, {"scheduled_for_utc": AT.isoformat()})
    elif case == "chat deleted":
        with agent_db() as s:
            s.query(AuditLog).update({AuditLog.details: {"via": "assistant", "chat_id": 12345}})
    elif case == "posted early":
        change(agent_db, PostPlatform, 1, posted_at=AT - timedelta(minutes=5))
    elif case == "days ago":
        now = AT + timedelta(days=2)
    else:
        change(agent_db, PostPlatform, 1, scheduled_for=None)
    before = len(messages(agent_db, chat))
    assert schedule_check.tell_in_chats(now) == 0 and len(messages(agent_db, chat)) == before


def test_a_video_too_in_the_chat_it_was_scheduled_in(agent_db, chat):  # noqa: F811
    other = new_chat(agent_db, ADA)
    scheduled(agent_db, "video", 5, {"via": "assistant", "chat_id": other})
    change(agent_db, SavedVideo, 9, scheduled_for=AT, scheduled_by_id=ADA.id, due_notified_at=AT)
    change(agent_db, PostPlatform, 1, scheduled_for=None)
    with agent_db() as s:
        s.add(VideoPostAttempt(id=1, saved_video_id=9, state="Sending", step="video", attempted_at=datetime.now(timezone.utc)))
    assert schedule_check.tell_in_chats(NOW) == 0  # still uploading
    change(agent_db, SavedVideo, 9, posted_at=AT + timedelta(minutes=2), post_url=URL)
    assert schedule_check.tell_in_chats(NOW + timedelta(minutes=1)) == 1
    assert last(agent_db, other).content[0]["text"].startswith("I checked: video 5 (“Copilot demo”) is on LinkedIn.")
    assert last(agent_db, chat).content[0]["text"] == "Scheduled."


def test_one_that_breaks_does_not_stop_the_others(agent_db, chat, monkeypatch):  # noqa: F811
    change(agent_db, PostPlatform, 1, status="Posted", posted_at=AT + timedelta(seconds=48))
    change(agent_db, SavedVideo, 9, scheduled_for=AT)
    real = schedule_check._look
    monkeypatch.setattr(schedule_check, "_look", lambda kind, *a: 1 / 0 if kind == "video" else real(kind, *a))
    assert schedule_check.tell_in_chats(NOW) == 1
