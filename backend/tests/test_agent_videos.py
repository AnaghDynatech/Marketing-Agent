"""The Video Agent from the chat (agent/tools/videos.py): the questions, when it starts at once, the live steps, Stop,
the card with the videos, and saving them. The YouTube part is a fake here."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from agent_fakes import JOY, agent_db, messages, new_chat, of_type, text_of, turn, use_model  # noqa: F401

from agent import usage_report
from agent.llm.fake import text_response, tool_response
from agent.runs import run_manager
from agent.tools import registry
from agent.tools.registry import ConfirmPreview, ToolContext, execute_tool
from app import video_captions, video_saves
from app.db.models import AgentMessage, AgentTraceEvent, AuditLog, Industry, Job, SavedVideo, Source, Video, VideoReview, VideoTranscript
from app.routers import videos as videos_router
from content_agent import usage as usage_log
from research_agent import progress
from video_agent import caption as writer
from video_agent import transcripts
from video_agent.agent import VideoRunResult, video_item

COMMAND = "Run the Video Agent to find new videos."
IT3 = {"industry": "IT", "video_count": 3}
LEFT_OUT = [{"title": "Xbox news", "url": "https://y.example/x", "reason": "Not a Dynatech product."}]


def add_video(get_session, n: int) -> dict:
    with get_session() as s:
        row = Video(industry_id=1, video_id=f"VID{n:08d}", url=f"https://www.youtube.com/watch?v=VID{n:08d}", title=f"Fabric tip {n}",
                    description="A long description.", duration_seconds=95, channel="Microsoft Azure",
                    published_at=datetime(2026, 12, 20 + n, tzinfo=timezone.utc))
        s.add(row)
        s.flush()
        return video_item(row)


@pytest.fixture
def videos(agent_db, monkeypatch):  # noqa: F811
    """A Video Agent that reports its steps, keeps its videos and says how it was called; and downloads that only
    note that they were started."""
    seen = SimpleNamespace(calls=[], result=None, on_step=None, error=None, downloads=[])

    def run(config, industry, count=3, user_id=None):
        seen.calls.append({"industry": industry, "count": count, "user": user_id})
        progress.step("channels", "Reading 2 YouTube sources")
        progress.note("5 new videos from the last 20 days")
        if seen.on_step:
            seen.on_step()
        if seen.error:
            raise seen.error
        progress.step("scope", "Checking 4 videos against Dynatech's scope")
        usage_log.record(SimpleNamespace(model="gpt-judge", usage=SimpleNamespace(
            input_tokens=700, output_tokens=50, input_tokens_details=None)), "research")
        return seen.result or VideoRunResult(
            industry=industry, status="ok", requested=count, message=f"Saved {count} videos, left out 1.",
            videos=[add_video(agent_db, n) for n in range(1, count + 1)], left_out=LEFT_OUT, new_count=5, checked_count=4,
        )

    monkeypatch.setattr(videos_router, "get_session", agent_db)
    monkeypatch.setattr(videos_router, "run_video_agent", run)
    monkeypatch.setattr(video_saves, "start", lambda saved_id, *a: seen.downloads.append(saved_id))
    monkeypatch.setattr(video_saves, "progress", lambda saved_id: {"stage": "waiting", "percent": 0})
    with agent_db() as s:
        s.add_all([Source(source_type="video", category="Azure", url=f"https://y{i}.example", industry_id=1) for i in range(2)])
        s.add(Source(source_type="blog", category="Blog", url="https://b.example", industry_id=1))
    return seen


def ctx(chat: int = 7, run=None) -> ToolContext:
    return ToolContext(conversation_id=chat, user_id=JOY.id, user_name=JOY.name, user_role=JOY.role, run=run,
                       tool_use_id="t1", step_key="k1")


def call(name: str, args: dict, **kw):
    out = execute_tool(ctx(**kw), {"id": "t1", "name": name, "input": args})
    return out, out.content[0]["text"]


def preview(args: dict, chat: int = 7):
    return registry.confirm_preview(ctx(chat), {"id": "t1", "name": "run_video_agent", "input": args})


# ---------------------------------------------------------------------------
# what is asked first, and when it starts


def test_everything_the_person_did_not_say_is_asked_in_one_go(agent_db, videos):  # noqa: F811
    out = preview({})
    text = out.content[0]["text"]
    assert not out.is_error and "all in ONE call" in text
    assert "1. Which industry" in text and "“IT” (2 YouTube sources)" in text and "Another industry" in text
    assert "2. How many new videos?" in text and "“3” (recommended)" in text
    assert "Which industry" not in (left := preview({"industry": "it"}).content[0]["text"]) and "How many" in left
    assert "How many" not in (left := preview({"video_count": 5}).content[0]["text"]) and "Which industry" in left
    assert not videos.calls


def test_the_command_asks_then_the_answers_start_the_run_without_a_card(agent_db, videos):  # noqa: F811
    ask = {"questions": [
        {"question": "Which industry?", "header": "Industry", "options": [
            {"label": "IT", "description": "2 channels"}, {"label": "Another industry", "description": "Needs channels"}]},
        {"question": "How many new videos?", "header": "Videos", "options": [
            {"label": "3", "description": "Usual"}, {"label": "5", "description": "More"}]}]}
    use_model(tool_response(("run_video_agent", {})), tool_response(("ask_user", ask)),
              tool_response(("run_video_agent", {"industry": "IT", "video_count": 5})), text_response("Done."))
    chat = new_chat(agent_db, JOY)
    events = turn(chat, JOY, text=COMMAND)
    assert not videos.calls and len(of_type(events, "questions")[0]["questions"]) == 2
    assert of_type(events, "tool_result")[0]["ok"]  # a question, not a failure
    events = turn(chat, JOY, answers={"Which industry?": "IT", "How many new videos?": "5"})
    assert not of_type(events, "confirm")
    assert videos.calls == [{"industry": "IT", "count": 5, "user": JOY.id}]


@pytest.mark.parametrize("text, direct", [
    (COMMAND, True),
    ("please start video agent", True),
    ("What does the Video Agent do?", False),
    ("Don't run the Video Agent", False),
    ("Run the Research Agent", False),
])
def test_only_a_message_that_asks_for_the_run_skips_the_card(agent_db, videos, text, direct):  # noqa: F811
    chat = new_chat(agent_db, JOY)
    with agent_db() as s:
        s.add(AgentMessage(conversation_id=chat, role="user", content=[{"type": "text", "text": text}], status="complete"))
    card = preview(IT3, chat)
    if direct:
        assert card is None
    else:
        assert isinstance(card, ConfirmPreview)
        assert "up to 3 new videos for IT" in card.lines[0] and "2 YouTube sources" in card.lines[1]


def test_one_message_starts_one_run_and_a_second_asks(agent_db, videos):  # noqa: F811
    use_model(tool_response(("run_video_agent", IT3)), tool_response(("run_video_agent", IT3)))
    events = turn(new_chat(agent_db, JOY), JOY, text=COMMAND)
    assert len(videos.calls) == 1 and of_type(events, "confirm")


def test_only_industries_with_youtube_sources_can_run(agent_db, videos):  # noqa: F811
    with agent_db() as s:
        s.add(Industry(id=2, name="Retail"))
        s.add(Source(source_type="blog", category="Blog", url="https://r.example", industry_id=2))
    out = preview({"industry": "Retail", "video_count": 3})
    assert out.is_error and "no YouTube sources" in out.content[0]["text"] and "IT" in out.content[0]["text"]
    assert "Retail" not in preview({}).content[0]["text"]
    with agent_db() as s:
        s.query(Source).filter_by(source_type="video").delete()
    out = preview({})
    assert out.is_error and "Sources page" in out.content[0]["text"]


# ---------------------------------------------------------------------------
# the run


def test_the_steps_show_live_and_stay_and_the_videos_come_as_a_card(agent_db, videos):  # noqa: F811
    model = use_model(tool_response(("run_video_agent", IT3)), text_response("I'd post the first."))
    chat = new_chat(agent_db, JOY)
    events = turn(chat, JOY, text=COMMAND)

    assert [e["text"] for e in of_type(events, "progress")] == [
        "Reading 2 YouTube sources", "Checking 4 videos against Dynatech's scope"]
    assert [e["note"] for e in of_type(events, "progress_note")] == ["5 new videos from the last 20 days"]
    card = of_type(events, "card")[0]["card"]
    assert (card["kind"], card["made"], card["industry"], len(card["videos"])) == ("videos", "found", "IT", 3)
    assert card["left_out"] == LEFT_OUT
    assert "description" not in card["videos"][0] and card["videos"][0]["url"] == "https://www.youtube.com/watch?v=VID00000001"

    kept = next(m for m in messages(agent_db, chat) if m.role == "tool")
    assert kept.meta["cards"] == [card]  # there again after a reload
    steps = next(iter(kept.meta["tools"].values()))["steps"]
    assert steps[0] == {"text": "Reading 2 YouTube sources", "note": "5 new videos from the last 20 days"}
    told = text_of(model.calls[-1]["messages"][-1])
    assert "3 new videos kept for IT" in told and "[video 1] Fabric tip 1" in told and "Xbox news: Not a" in told


def test_the_run_is_recorded_for_the_person_and_counted_as_the_video_agents(agent_db, videos):  # noqa: F811
    use_model(tool_response(("run_video_agent", IT3)), text_response("Done."))
    turn(new_chat(agent_db, JOY), JOY, text=COMMAND)
    with agent_db() as s:
        row = s.query(AuditLog).filter_by(action="video_agent_run").one()
        assert row.user_id == JOY.id and row.details["via"] == "assistant"
        assert s.query(Job).one().status == "succeeded"
        assert s.query(AgentTraceEvent).filter_by(type="tool_llm").one().input_tokens == 700
        models = {m["model"]: m["use"] for m in usage_report.usage(s, 30)["models"]}
        assert models["gpt-judge"] == ["videos"]
        names = [t["name"] for r in usage_report.runs(s, 30)["items"] for t in r["tools"]]
        assert "Ran the Video Agent" in names


def test_stop_ends_the_run_at_the_next_step(agent_db, videos, monkeypatch):  # noqa: F811
    use_model(tool_response(("run_video_agent", IT3)), text_response("never said"))
    chat = new_chat(agent_db, JOY)
    videos.on_step = lambda: run_manager.cancel(chat)
    stopped = VideoRunResult(industry="IT", status="stopped", requested=3, message="Stopped. 1 video was already saved.")

    def run(config, industry, count=3, user_id=None):  # as run_video_agent does: what was saved stays
        progress.step("channels", "Reading")
        videos.on_step()
        with pytest.raises(progress.RunStopped):
            progress.step("scope", "Checking")
        stopped.videos = [add_video(agent_db, 1)]
        return stopped

    monkeypatch.setattr(videos_router, "run_video_agent", run)
    events = turn(chat, JOY, text=COMMAND)
    result = of_type(events, "tool_result")[0]
    assert not result["ok"] and result["summary"] == "Stopped: 1 video saved"
    assert len(of_type(events, "card")[0]["card"]["videos"]) == 1
    assert [e["text"] for e in of_type(events, "progress")] == ["Reading"]
    assert of_type(events, "run_completed")[0]["status"] == "stopped"
    with agent_db() as s:
        assert s.query(Job).one().status == "failed"


@pytest.mark.parametrize("status, message, is_error, said", [
    ("no_new", "No new videos. All 2 videos were checked before.", False, "checked before"),
    ("failed", "The YouTube daily quota is used up.", True, "quota is used up"),
    ("in_progress", "Already running.", True, "try again"),
])
def test_no_videos_says_why(agent_db, videos, status, message, is_error, said):  # noqa: F811
    videos.result = VideoRunResult(industry="IT", status=status, requested=3, message=message)
    out, text = call("run_video_agent", IT3)
    assert out.is_error is is_error and said in " ".join(text.split()) and out.cards == []


def test_when_all_are_left_out_the_card_says_which_and_why(agent_db, videos):  # noqa: F811
    videos.result = VideoRunResult(industry="IT", status="no_match", requested=3, message="Checked 1 new video.",
                                   left_out=LEFT_OUT, warnings=["Couldn't read a length."],
                                   skipped_sources=[{"category": "Azure", "url": "u", "reason": "HTTP 404"}])
    out, text = call("run_video_agent", IT3)
    assert not out.is_error and out.summary == "No new videos"
    assert out.cards[0]["videos"] == [] and out.cards[0]["left_out"] == LEFT_OUT
    assert out.cards[0]["notes"] == ["Couldn't read Azure: HTTP 404", "Couldn't read a length."]


def test_fewer_videos_than_asked_is_said(agent_db, videos):  # noqa: F811
    videos.result = VideoRunResult(industry="IT", status="ok", requested=3, message="Saved 1 video.",
                                   videos=[add_video(agent_db, 1)])
    _, text = call("run_video_agent", IT3)
    assert "They asked for 3" in text


def test_an_unexpected_error_does_not_leave_the_job_running(agent_db, videos):  # noqa: F811
    videos.error = RuntimeError("boom")
    out, _ = call("run_video_agent", IT3)
    assert out.is_error
    with agent_db() as s:
        assert s.query(Job).one().status == "failed"


# ---------------------------------------------------------------------------
# saving


def test_save_starts_the_download_and_shows_the_videos(agent_db, videos):  # noqa: F811
    ids = [add_video(agent_db, n)["id"] for n in (1, 2)]
    out, text = call("save_videos", {"video_ids": [*ids, ids[0]]})
    assert not out.is_error and len(videos.downloads) == 2 and out.summary == "Saving 2 videos"
    assert out.cards[0]["made"] == "saved" and [v["id"] for v in out.cards[0]["videos"]] == ids
    assert "saved" not in out.cards[0]["videos"][0]  # where it is now, the page reads itself
    with agent_db() as s:
        assert {v.saved_by_id for v in s.query(SavedVideo)} == {JOY.id}
    call("save_videos", {"video_ids": ids})
    assert len(videos.downloads) == 2  # already saving: not started twice


def test_a_video_that_does_not_exist_saves_nothing(agent_db, videos):  # noqa: F811
    first = add_video(agent_db, 1)["id"]
    out, text = call("save_videos", {"video_ids": [first, 99]})
    assert out.is_error and "no video 99" in text and not videos.downloads


# ---------------------------------------------------------------------------
# the caption

SAID = "Fabric lets one team see every capacity in one place."
FIRST = f"See every capacity at a glance.\n\nFabric shows it in one place, so teams act early.\n\n{writer.CTA_LINE}"


@pytest.fixture
def captions(agent_db, videos, monkeypatch):  # noqa: F811
    """A saved video with its stored transcript, and a caption writer that answers what the test says."""
    video_id = add_video(agent_db, 1)["id"]
    with agent_db() as s:
        s.add(SavedVideo(id=30, video_id=video_id, status="ready", file_link="x.mp4", saved_by_id=JOY.id))
        s.add(VideoTranscript(video_url="https://www.youtube.com/watch?v=VID00000001", video_id="VID00000001",
                              has_transcript=True, transcript_text=SAID))
    seen = SimpleNamespace(id=video_id, calls=[], answer=writer.VideoCaption(FIRST, ["#Fabric", "#AI", "#Data"]))

    def write(llm, **kw):
        seen.calls.append(kw)
        usage_log.record(SimpleNamespace(model="gpt-caption", usage=SimpleNamespace(
            input_tokens=300, output_tokens=60, input_tokens_details=None)), "video_caption")
        return seen.answer

    for module in (video_captions, transcripts):
        monkeypatch.setattr(module, "get_session", agent_db)
    monkeypatch.setattr(video_captions, "ContentLLM", lambda _config: None)
    monkeypatch.setattr(video_captions, "load_content_config", lambda: SimpleNamespace(azure=None))
    monkeypatch.setattr(video_captions.writer, "write_caption", write)
    return seen


def caption(video_id: int, **args):
    out, text = call("write_video_caption", {"video_id": video_id, **args})
    return out, text


def test_a_caption_is_written_from_the_transcript_as_asked_with_its_steps(agent_db, captions):  # noqa: F811
    use_model(tool_response(("write_video_caption", {"video_id": captions.id, "request": "focus on cost"})),
              text_response("Written."))
    events = turn(new_chat(agent_db, JOY), JOY, text="Write the caption for the first video, focus on cost")
    assert not of_type(events, "confirm")
    sent = captions.calls[0]
    assert (sent["transcript"], sent["request"], sent["current"]) == (SAID, "focus on cost", None)
    assert [e["text"] for e in of_type(events, "progress")] == ["Reading the video's transcript", "Writing the caption"]
    card = of_type(events, "card")[0]["card"]
    assert (card["kind"], card["made"], card["video"]["id"]) == ("caption", "written", captions.id)
    assert card["text"].endswith("#Fabric #AI #Data") and "change" not in card
    with agent_db() as s:
        assert {m["model"]: m["use"] for m in usage_report.usage(s, 30)["models"]}["gpt-caption"] == ["videos"]


def test_a_change_starts_from_the_caption_there_is_shows_before_and_after_and_can_be_undone(agent_db, captions):  # noqa: F811
    caption(captions.id)
    was = captions.answer.text
    captions.answer = writer.VideoCaption(FIRST.replace("See every capacity", "Know every capacity"), ["#Fabric"],
                                          could_not="The video names no price.", differs=["1 hashtags"])
    out, text = caption(captions.id, request="stronger first line, one hashtag, add the price")
    assert captions.calls[-1]["current"] == was
    card = out.cards[0]
    assert card["made"] == "changed" and card["could_not"] == "The video names no price."
    assert {"kind": "removed", "text": "See every capacity at a glance."} in card["change"]["parts"]
    assert card["change"]["hashtags"]["after"] == ["#Fabric"]
    assert "names no price" in text and "1 hashtags" in text
    out, _ = caption(captions.id, undo=True)
    assert out.cards[0]["text"] == was and len(captions.calls) == 2  # put back, not written again
    assert "LinkedIn caption now:\n" + was in call("read_video", {"video_id": captions.id})[1]


def test_words_that_arent_from_the_video_are_in_the_card_and_the_person_is_told(agent_db, captions):  # noqa: F811
    marks = [{"text": "Join us on 15 March", "why": "Given in the request."}]
    captions.answer = writer.VideoCaption(FIRST + "\n\nJoin us on 15 March.", ["#Fabric"], not_in_video=marks)
    out, text = caption(captions.id, request="add our event on 15 March")
    assert out.cards[0]["not_in_video"] == marks
    assert "“Join us on 15 March” (Given in the request.)" in text and "check them before posting" in text
    assert "not from the video: “Join us on 15 March”" in call("read_video", {"video_id": captions.id})[1]
    assert caption(captions.id)[0].cards[0]["not_in_video"] == marks  # shown again later: still marked


def test_asking_without_a_wish_shows_the_caption_there_is(agent_db, captions):  # noqa: F811
    caption(captions.id)
    out, _ = caption(captions.id)
    assert len(captions.calls) == 1 and out.cards[0]["made"] == "same" and out.summary == "Showing the caption"
    caption(captions.id, start_over=True)
    assert len(captions.calls) == 2


def test_a_caption_in_review_is_not_changed(agent_db, captions):  # noqa: F811
    with agent_db() as s:
        s.add(VideoReview(saved_video_id=30, stage="marketing", status="pending", caption="Sent", requested_by_id=JOY.id))
    out, text = caption(captions.id, request="shorter")
    assert out.is_error and "in Marketing review" in text and not captions.calls


def test_a_video_not_saved_yet_is_saved_too_and_an_unknown_one_is_refused(agent_db, captions, videos):  # noqa: F811
    other = add_video(agent_db, 2)["id"]
    with agent_db() as s:
        s.add(VideoTranscript(video_url="https://www.youtube.com/watch?v=VID00000002", video_id="VID00000002",
                              has_transcript=True, transcript_text=SAID))
    out, text = caption(other, request="short")
    assert not out.is_error and len(videos.downloads) == 1 and "downloading now" in text
    assert caption(99)[0].is_error and caption(captions.id, undo=True)[0].is_error
