"""Saved videos: the transcript is stored when a video is saved, and the LinkedIn caption is written by AI from it
(video_agent/transcripts.py, video_agent/caption.py, app/video_captions.py, POST /videos/saved/{id}/caption).

No real database, network, YouTube or model: an in-memory SQLite database stands in for Postgres, the subtitles
reader and the model are fakes, and any network connection other than loopback fails the test.
"""
from __future__ import annotations

import contextlib
import json
import socket
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import video_captions, video_reviews, video_saves
from app.auth import CurrentUser, get_current_user
from app.db.models import AuditLog, Base, Industry, Platform, SavedVideo, User, Video, VideoTranscript
from app.routers import videos as videos_router
from content_agent.llm_client import ContentLLMError
from research_agent.fetchers._http import FetchError
from video_agent import caption as writer
from video_agent import transcripts
from video_agent.subtitles import Subtitles

URL = "https://www.youtube.com/watch?v=AAAAAAAAAAA"
SAID = ("Supplier engagement in Dynamics 365 Supply Chain Management lets buyers send purchase orders to suppliers "
        "and see their confirmations in one workspace. Late confirmations are flagged so buyers can act early.")

GOOD_CAPTION = (
    "Late supplier confirmations should never decide which orders ship on time.\n\n"
    "See how supplier engagement in Dynamics 365 Supply Chain Management puts purchase orders and confirmations in "
    "one workspace, so buyers spot late ones early and act.\n\n"
    "\N{MOVIE CAMERA} Watch the video to see it in action."
)
GOOD_TAGS = ["Dynamics365", "SupplyChain", "Procurement"]


# --------------------------------------------------------------------------------------------- test doubles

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
    """An in-memory database with one kept video, its saved copy, a user and the LinkedIn platform."""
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

    for module in (transcripts, video_captions, video_saves, videos_router):
        monkeypatch.setattr(module, "get_session", get_session)
    monkeypatch.setattr(video_captions, "_locks", {})
    with get_session() as s:
        s.add_all([
            Industry(id=1, name="IT"),
            User(id=7, email="person@example.com", name="Joydeep", role="user"),
            Platform(id=1, name="LinkedIn", is_enabled=True, tone_rules={"tone": "professional"}),
            Video(id=5, industry_id=1, video_id="AAAAAAAAAAA", url=URL, title="Supplier Engagement in Dynamics 365",
                  description="Send purchase orders to suppliers and track confirmations.", duration_seconds=74,
                  channel="Microsoft Dynamics 365"),
        ])
        s.flush()
        s.add(SavedVideo(id=30, video_id=5, status="ready", file_link="x.mp4", saved_by_id=7))
    return get_session


class FakeSubtitles:
    """Stands in for YouTube's subtitles: counts the reads."""

    def __init__(self, result):
        self.result, self.calls = result, 0

    def __call__(self, url):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def youtube(monkeypatch):
    fake = FakeSubtitles(Subtitles(True, SAID, "en"))
    monkeypatch.setattr(transcripts, "fetch_subtitles", fake)
    return fake


class FakeLLM:
    """Stands in for the Content Agent's model: answers each call with the next (caption, hashtags) pair, or
    (caption, hashtags, could_not_do, not_in_video as (text, why) pairs) for a request."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def _call_with_fallback(self, build_kwargs):
        kwargs = build_kwargs("content-model")
        self.calls.append(kwargs)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        caption, tags, *asked = answer
        extra = {"could_not_do": asked[0]} if asked else {}
        if len(asked) > 1:
            extra["not_in_video"] = [{"text": t, "why": w} for t, w in asked[1]]
        call = SimpleNamespace(type="function_call", name=writer.TOOL_NAME,
                               arguments=json.dumps({"caption": caption, "hashtags": tags, **extra}))
        return SimpleNamespace(output=[call])


@pytest.fixture
def llm(monkeypatch):
    fake = FakeLLM((GOOD_CAPTION, GOOD_TAGS))
    monkeypatch.setattr(video_captions, "ContentLLM", lambda _config: fake)
    monkeypatch.setattr(video_captions, "load_content_config", lambda: SimpleNamespace(azure=None))
    return fake


@pytest.fixture
def client(db):
    app = FastAPI()
    app.include_router(videos_router.router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(7, "person@example.com", "Joydeep", "user")
    return TestClient(app)


def _captions_written(get_session) -> list[dict]:
    with get_session() as s:
        return [r.details for r in s.query(AuditLog).filter_by(action=video_captions.ACTION).order_by(AuditLog.id)]


# --------------------------------------------------------------------------------------- the stored transcript

def test_the_transcript_is_read_from_youtube_once_and_kept(db, youtube):
    first = transcripts.keep_transcript(URL, 74)
    again = transcripts.keep_transcript(URL, 74)
    assert youtube.calls == 1
    assert first == again == transcripts.Transcript(True, SAID, "en")
    with db() as s:
        row = s.query(VideoTranscript).one()
        assert (row.video_url, row.video_id, row.has_transcript, row.duration_seconds) == (URL, "AAAAAAAAAAA", True, 74)


def test_no_subtitles_on_youtube_is_kept_as_a_fact(db, monkeypatch):
    fake = FakeSubtitles(Subtitles(False))
    monkeypatch.setattr(transcripts, "fetch_subtitles", fake)
    assert transcripts.keep_transcript(URL).available is False
    assert transcripts.keep_transcript(URL).available is False
    assert fake.calls == 1


def test_a_read_that_failed_this_time_is_not_kept_so_the_next_try_reads_again(db, monkeypatch):
    fake = FakeSubtitles(FetchError("YouTube is blocking subtitle requests"))
    monkeypatch.setattr(transcripts, "fetch_subtitles", fake)
    with pytest.raises(FetchError):
        transcripts.keep_transcript(URL)
    assert transcripts.stored_transcript(URL) is None
    fake.result = Subtitles(True, SAID, "en")
    assert transcripts.keep_transcript(URL).text == SAID
    assert fake.calls == 2


def test_a_transcript_stored_under_another_link_to_the_same_video_is_used(db, youtube):
    with db() as s:
        s.add(VideoTranscript(video_url="https://youtu.be/AAAAAAAAAAA", video_id="AAAAAAAAAAA", has_transcript=True,
                              transcript_text=SAID, transcript_language="en"))
    assert transcripts.keep_transcript(URL).text == SAID
    assert youtube.calls == 0


def test_saving_a_video_stores_its_transcript_and_a_transcript_problem_never_fails_the_save(db, youtube, monkeypatch):
    video_saves.keep_transcript(URL, 74)
    assert transcripts.stored_transcript(URL).text == SAID

    monkeypatch.setattr(transcripts, "keep_transcript", FakeSubtitles(FetchError("blocked")))
    video_saves.keep_transcript(URL, 74)  # no exception
    monkeypatch.setattr(transcripts, "keep_transcript", FakeSubtitles(RuntimeError("bug")))
    video_saves.keep_transcript(URL, 74)  # no exception


# ----------------------------------------------------------------------------------------- the caption writer

def test_the_caption_is_written_from_the_transcript_with_the_house_rules():
    fake = FakeLLM((GOOD_CAPTION, GOOD_TAGS))
    written = writer.write_caption(fake, title="Supplier Engagement", channel="Microsoft Dynamics 365",
                                   description="Track confirmations.", transcript=SAID,
                                   tone_rules={"tone": "professional"})
    assert len(fake.calls) == 1 and written.problems == []
    assert written.hashtags == ["#Dynamics365", "#SupplyChain", "#Procurement"]
    assert written.text == GOOD_CAPTION + "\n\n#Dynamics365 #SupplyChain #Procurement"
    sent = fake.calls[0]
    assert SAID in sent["input"] and "length" not in sent["input"]  # the caption never states the video's length
    assert "Microsoft Dynamics 365" in sent["instructions"]
    assert "never say or suggest that DynaTech made the video" in sent["instructions"]
    assert writer.CTA_LINE in sent["instructions"] and "sales@" not in sent["instructions"]
    assert 'Prefer "AI" or "Copilot" over technical terms' in sent["instructions"]
    assert "transcript" in sent["instructions"] and '"professional"' in sent["instructions"]
    assert sent["tool_choice"] == {"type": "function", "name": writer.TOOL_NAME}


def test_without_a_transcript_the_caption_is_written_from_the_title_and_description_only():
    fake = FakeLLM((GOOD_CAPTION, GOOD_TAGS))
    writer.write_caption(fake, title="T", channel="C", description="D", transcript=None)
    assert "There is no transcript" in fake.calls[0]["instructions"]
    assert "transcript (what is said" not in fake.calls[0]["input"]


def test_a_caption_that_breaks_the_house_rules_is_sent_back_once():
    bad = ("Too short, with an emoji 🚀 and a link https://example.com", ["OnlyOne"])
    fake = FakeLLM(bad, (GOOD_CAPTION, GOOD_TAGS))
    written = writer.write_caption(fake, title="T", channel="C", description="D", transcript=SAID)
    assert len(fake.calls) == 2
    assert "Your previous answer broke these rules" in fake.calls[1]["input"]
    assert "emoji" in fake.calls[1]["input"] and "hashtags" in fake.calls[1]["input"]
    assert written.caption == GOOD_CAPTION and written.problems == []


def test_a_very_long_transcript_is_cut_and_says_so():
    fake = FakeLLM((GOOD_CAPTION, GOOD_TAGS))
    writer.write_caption(fake, title="T", channel="C", description="D", transcript="word " * 5000)
    assert "[... the rest is cut]" in fake.calls[0]["input"]


def test_the_caption_follows_the_saturday_video_guidelines_and_never_states_length_sharing_or_the_company():
    def problems(caption, tags=GOOD_TAGS, company_video=False):
        return writer.check(caption, tags, company_video)

    assert problems(GOOD_CAPTION) == []
    guidelines_example = ("Every shift should start with clarity, not a scramble for information.\n\n"
                          "See how Work IQ gives production supervisors an instant shift briefing, helps fix quality "
                          "issues fast and makes every shift handoff clean.\n\n" + writer.CTA_LINE)
    assert problems(guidelines_example, ["Manufacturing", "AI", "WorkIQ"]) == []
    old_style = ("Visibility gaps make storage decisions risky as your Azure estate grows.\n\n"
                 "We're sharing Microsoft's Azure video on Azure Storage Discovery, from DynaTech Systems.\n\n"
                 "Watch the 90-second clip above to see how to deploy a workspace.\n\n"
                 "Book a demo: sales@dynatechconsultancy.com")
    found = " | ".join(problems(old_style))
    for rule in ("paragraphs", "the last line must be exactly", "video's length", "names DynaTech", "we're sharing",
                 "clip above", "no URL or email"):
        assert rule in found
    long_hook = GOOD_CAPTION.replace("Late supplier confirmations should", "Late and missing supplier confirmations "
                                     "that nobody chases in time should")
    assert any("at most 12 words" in p for p in problems(long_hook))
    assert any("only one emoji" in p for p in problems(GOOD_CAPTION.replace("Late", "\N{ROCKET} Late")))
    assert any("no URL" in p for p in problems(GOOD_CAPTION.replace("one workspace", "https://example.com")))
    assert any("game-changing" in p for p in problems(GOOD_CAPTION.replace("See how", "See how a game-changing")))
    assert any("British spelling" in p for p in problems(GOOD_CAPTION.replace("act.", "prioritise.")))
    # Marketing's review (21 Dec 2026): no competitor names, in video captions too.
    assert any("another company's platform (AWS)" in p
               for p in problems(GOOD_CAPTION.replace("See how", "Unlike tools on AWS, see how")))
    assert any("2 hashtags" in p for p in problems(GOOD_CAPTION, ["Dynamics365", "AI"]))
    # A DynaTech video may name DynaTech's product, as the material does.
    dynatech = GOOD_CAPTION.replace("supplier engagement in", "DynaTech's Supplier Accelerator, built on")
    assert problems(dynatech, company_video=True) == [] and problems(dynatech) != []


def test_the_last_line_is_put_right_in_code_and_tags_naming_other_platforms_are_dropped():
    assert writer.names_company("DynaTech's Manufacturing Accelerator", "DynaTech Systems", None, None)
    assert not writer.names_company("Supplier Engagement", "Microsoft Dynamics 365", "Track confirmations.", SAID)
    body = GOOD_CAPTION.rsplit("\n\n", 1)[0]
    old_close = body + ("\n\n\N{MOVIE CAMERA} Watch the video to see it in action, and book a technical demo:\n"
                        "sales@dynatechconsultancy.com")
    for answer in (body, old_close):
        fake = FakeLLM((answer, GOOD_TAGS + ["SAP"]))
        written = writer.write_caption(fake, title="T", channel="Microsoft Dynamics 365", description="D",
                                       transcript=SAID)
        assert written.caption == GOOD_CAPTION and written.problems == [] and len(fake.calls) == 1
        assert written.hashtags == ["#Dynamics365", "#SupplyChain", "#Procurement"]
    assert "The video is not DynaTech's" in fake.calls[0]["instructions"]
    fake = FakeLLM((GOOD_CAPTION, GOOD_TAGS))
    writer.write_caption(fake, title="Manufacturing Accelerator", channel="DynaTech Systems", description="D",
                         transcript=SAID)
    assert "The material names DynaTech" in fake.calls[0]["instructions"]


# --------------------------------------------------------------------------------- written once, then kept

def test_the_caption_is_written_once_then_kept_and_write_again_writes_a_new_one(db, youtube, llm):
    first = video_captions.caption_for(5, 30, 7)
    again = video_captions.caption_for(5, 30, 7)
    assert len(llm.calls) == 1
    assert first["fresh"] is True and again["fresh"] is False  # only a new caption is typed out in the dialog
    assert {**first, "fresh": False} == again
    assert first["from"] == "transcript" and first["written_by"] == "Joydeep"
    assert first["text"].endswith("#Dynamics365 #SupplyChain #Procurement")
    assert "transcript" in first["note"]

    video_captions.caption_for(5, 30, 7, rewrite=True)
    assert len(llm.calls) == 2
    assert [d["rewrite"] for d in _captions_written(db)] == [False, True]


def test_the_caption_uses_the_transcript_stored_when_the_video_was_saved(db, youtube, llm):
    video_saves.keep_transcript(URL, 74)  # Save
    assert youtube.calls == 1
    video_captions.caption_for(5, 30, 7)
    assert youtube.calls == 1  # not read again
    assert SAID in llm.calls[0]["input"]


def test_when_youtube_has_no_transcript_the_caption_says_where_it_came_from(db, monkeypatch, llm):
    monkeypatch.setattr(transcripts, "fetch_subtitles", FakeSubtitles(Subtitles(False)))
    item = video_captions.caption_for(5, 30, 7)
    assert item["from"] == video_captions.NO_TRANSCRIPT
    assert "YouTube has no transcript" in item["note"]


def test_when_youtube_cant_be_read_the_caption_is_written_from_the_description_and_says_so(db, monkeypatch, llm):
    monkeypatch.setattr(transcripts, "fetch_subtitles", FakeSubtitles(FetchError("blocked")))
    item = video_captions.caption_for(5, 30, 7)
    assert item["from"] == video_captions.TRANSCRIPT_UNREADABLE and "Write again" in item["note"]
    assert "There is no transcript" in llm.calls[0]["instructions"]


def test_when_the_model_fails_nothing_is_kept_and_the_reason_is_a_plain_sentence(db, youtube, monkeypatch):
    fake = FakeLLM(ContentLLMError("all deployments failed: 500"))
    monkeypatch.setattr(video_captions, "ContentLLM", lambda _config: fake)
    monkeypatch.setattr(video_captions, "load_content_config", lambda: SimpleNamespace(azure=None))
    with pytest.raises(video_captions.CaptionError, match="couldn't write a caption"):
        video_captions.caption_for(5, 30, 7)
    assert _captions_written(db) == []


# ------------------------------------------------------------------------ what the person asks for

SHORTER = "Late confirmations cost you orders.\n\nBuyers see purchase orders and confirmations in one workspace."


def test_a_request_changes_the_caption_they_have_from_the_transcript_and_wins_over_the_usual_shape():
    fake = FakeLLM((SHORTER, ["AI"], "The video names no price, so the cost is not in it."))
    now = writer.VideoCaption(GOOD_CAPTION, ["#Dynamics365", "#AI"]).text
    written = writer.write_caption(fake, title="T", channel="C", description="D", transcript=SAID,
                                   request="shorter, no last line, one hashtag, add the price", current=now)
    sent = fake.calls[0]
    assert len(fake.calls) == 1  # two paragraphs and one hashtag are what they asked for: not sent back
    assert written.caption == SHORTER and written.hashtags == ["#AI"]  # the usual last line isn't put back
    assert "no price" in written.could_not and written.problems == [] and written.differs
    assert SAID in sent["input"] and "add the price\n</request>" in sent["input"]
    assert f"<current_caption>\n{GOOD_CAPTION}\n</current_caption>" in sent["input"]
    assert "<current_hashtags>#Dynamics365 #AI</current_hashtags>" in sent["input"]
    assert "word for word" in sent["instructions"] and "Always write the caption" in sent["instructions"]


def test_a_request_never_brings_in_what_captions_never_say_but_their_own_words_are_left_alone():
    fake = FakeLLM((SHORTER + " It beats AWS.", ["AI"], ""), (SHORTER, ["AI"], ""))
    written = writer.write_caption(fake, title="T", channel="C", description="D", transcript=SAID,
                                   request="compare it with AWS", current=GOOD_CAPTION)
    assert len(fake.calls) == 2 and "AWS" in fake.calls[1]["input"] and written.caption == SHORTER
    own = SHORTER + " More at https://example.com"  # typed by the person
    fake = FakeLLM((own.replace("Late", "Missing"), ["AI"], ""))
    written = writer.write_caption(fake, title="T", channel="C", description="D", transcript=SAID,
                                   request="say missing", current=own)
    assert len(fake.calls) == 1 and "example.com" in written.caption


def test_the_first_caption_can_follow_a_request_too():
    fake = FakeLLM((GOOD_CAPTION, GOOD_TAGS, ""))
    writer.write_caption(fake, title="T", channel="C", description="D", transcript=SAID, request="focus on buyers")
    assert "Write a new caption that does it" in fake.calls[0]["instructions"]
    assert "<current_caption>\n" not in fake.calls[0]["input"] and "focus on buyers" in fake.calls[0]["input"]


def test_a_post_text_is_split_into_its_caption_and_hashtags():
    text = writer.VideoCaption(GOOD_CAPTION, ["#A", "#B"]).text
    assert writer.split_text(text) == (GOOD_CAPTION, ["#A", "#B"])
    assert writer.split_text("Be #1 today.") == ("Be #1 today.", [])


def test_a_change_uses_the_stored_transcript_and_the_text_in_the_box_and_keeps_what_it_replaced(client, db, youtube, llm):
    first = client.post("/videos/saved/30/caption", json={}).json()
    assert first["previous"] is None
    llm.answers = [(SHORTER, ["AI"], "")]
    mine = first["text"].replace("Late", "Missing")  # edited in the box, not saved yet
    changed = client.post("/videos/saved/30/caption", json={"request": "shorter", "current": mine}).json()
    assert youtube.calls == 1  # the transcript stored the first time is used
    assert "Missing supplier" in llm.calls[-1]["input"] and SAID in llm.calls[-1]["input"]
    assert changed["text"] == SHORTER + "\n\n#AI" and changed["previous"] == mine
    assert _captions_written(db)[-1]["request"] == "shorter"
    client.post("/videos/saved/30/caption", json={"request": "friendlier"})  # without the box: the newest one
    assert SHORTER in llm.calls[-1]["input"]


def test_a_request_nothing_of_which_can_be_done_changes_and_keeps_nothing(client, db, youtube, llm):
    first = client.post("/videos/saved/30/caption").json()
    llm.answers = [(GOOD_CAPTION, GOOD_TAGS, "The video names no price.")]
    answer = client.post("/videos/saved/30/caption", json={"request": "add the price"}).json()
    assert answer["text"] == first["text"] and answer["could_not"] == "The video names no price."
    assert answer["fresh"] is False and len(_captions_written(db)) == 1


def test_a_persons_own_edit_is_kept_word_for_word(client, db, youtube, llm):
    first = client.post("/videos/saved/30/caption").json()
    mine = "My own words, 50% mine.\n#AI\n#Mine"
    kept = client.put("/videos/saved/30/caption", json={"text": mine}).json()
    assert kept["text"] == mine and kept["from"] == "edited" and kept["previous"] == first["text"]
    again = client.post("/videos/saved/30/caption").json()  # opening it again: no new caption is written
    assert again["text"] == mine and len(llm.calls) == 1
    assert client.put("/videos/saved/30/caption", json={"text": "  "}).status_code == 400
    assert client.put("/videos/saved/999/caption", json={"text": "x"}).status_code == 404


# --------------------------------------------------------------------- what isn't from the video is marked

def _ask(request, *answers, current=None):
    fake = FakeLLM(*answers)
    return fake, writer.write_caption(fake, title="T", channel="C", description="D", transcript=SAID, request=request,
                                      current=current)


def _marked(written) -> list[str]:
    return [m["text"] for m in written.not_in_video]


def test_what_the_person_gives_goes_in_the_caption_and_is_marked_as_not_from_the_video():
    said = SHORTER + " Join our partner webinar on 15 March: https://example.com/join."
    fake, written = _ask("add our webinar on 15 March, https://example.com/join",
                         (said, ["AI"], "", [("join OUR partner webinar on 15 March", "The video doesn't mention it.")]))
    assert len(fake.calls) == 1 and written.caption == said and written.problems == []  # the link is theirs: kept
    assert written.not_in_video == [
        {"text": "Join our partner webinar on 15 March", "why": "The video doesn't mention it."},  # as in the caption
        {"text": "https://example.com/join", "why": writer.GIVEN},  # the model forgot it; without the full stop
    ]


def test_a_link_nobody_gave_and_a_competitor_are_still_sent_back():
    fake, written = _ask("add our link", (SHORTER + " https://made-up.example", ["AI"], ""), (SHORTER, ["AI"], "No link."))
    assert len(fake.calls) == 2 and written.caption == SHORTER and written.not_in_video == []
    fake, _ = _ask("say it beats AWS", (SHORTER + " It beats AWS.", ["AI"], ""), (SHORTER, ["AI"], "No competitors."))
    assert len(fake.calls) == 2


def test_dynatech_can_be_named_when_the_person_asks_and_is_marked():
    fake, written = _ask("say DynaTech sets this up", (SHORTER + " DynaTech sets this up.", ["AI"], ""))
    assert len(fake.calls) == 1 and written.not_in_video == [{"text": "DynaTech", "why": writer.GIVEN}]
    fake, _ = _ask("shorter", (SHORTER + " DynaTech sets this up.", ["AI"], ""), (SHORTER, ["AI"], ""))
    assert len(fake.calls) == 2


def test_a_number_that_is_nowhere_in_the_video_is_marked_even_when_the_model_says_nothing():
    _, written = _ask("focus on cost", (SHORTER + " It cuts costs by 30% in Dynamics 365.", ["Dynamics365"], ""))
    assert _marked(written) == ["30% in"] and "Check it" in written.not_in_video[0]["why"]
    fake = FakeLLM((GOOD_CAPTION.replace("one workspace", "3 workspaces"), GOOD_TAGS))  # without a request too
    written = writer.write_caption(fake, title="T", channel="C", description="D", transcript=SAID)
    assert _marked(written) == ["3 workspaces"]


def test_numbers_said_in_words_and_list_numbers_are_not_marked():
    source = "It has three parts, saves twenty-five percent and costs 1,200 dollars."
    text = "1. It has 3 parts\n2. It saves 25%\n3. It costs $1200"
    assert writer.not_from_video(text, [], source) == []


def test_marked_words_the_model_didnt_copy_exactly_are_still_found_and_what_the_video_says_isnt_marked():
    text = "Buyers act early.\n\nMeet our team at the supply chain summit in Pune."
    marks = writer.not_from_video(text, [
        {"text": "Meet the team at a supply chain summit, Pune", "why": "x"},
        {"text": "buyers can act early", "why": "wrong"}], "so buyers can act early. Buyers act early.")
    assert marks == [{"text": "Meet our team at the supply chain summit in Pune", "why": "x"}]


def test_what_nobody_gave_is_left_out_and_said_but_the_caption_is_still_written(client, db, youtube, llm):
    llm.answers = [(SHORTER, ["AI"], "The price isn't in the video. Give it to add it.")]
    answer = client.post("/videos/saved/30/caption", json={"request": "short, with the price"}).json()
    assert answer["text"].startswith(SHORTER) and answer["not_in_video"] == []
    assert "price" in answer["could_not"]


def test_the_marks_stay_with_the_words_through_changes_edits_undo_and_review(client, db, youtube, llm):
    event = " Join the webinar on 15 March."
    llm.answers = [(SHORTER + event, ["AI"], "", [(event.strip(), "Given in the request.")])]
    first = client.post("/videos/saved/30/caption", json={"request": "add our webinar on 15 March"}).json()
    marks = [{"text": "Join the webinar on 15 March", "why": "Given in the request."}]
    assert first["not_in_video"] == marks

    llm.answers = [(SHORTER.replace("Late", "Missing") + event, ["AI"], "", [])]  # the model forgets it this time
    changed = client.post("/videos/saved/30/caption", json={"request": "say missing"}).json()
    assert changed["not_in_video"] == marks
    edited = client.put("/videos/saved/30/caption", json={"text": "Mine." + event}).json()
    assert edited["not_in_video"] == marks
    gone = client.put("/videos/saved/30/caption", json={"text": "Mine."}).json()
    assert gone["not_in_video"] == []
    back = client.put("/videos/saved/30/caption", json={"text": gone["previous"]}).json()  # undo
    assert back["not_in_video"] == marks
    with db() as s:
        saved = s.get(SavedVideo, 30)
        assert video_reviews.current_caption(s, saved, None, {})["not_in_video"] == marks
        sent = SimpleNamespace(id=1, status="pending", caption="Sent." + event, requested_at=None, requested_by_id=7)
        assert video_reviews.current_caption(s, saved, sent, {})["not_in_video"] == marks


# ------------------------------------------------------------------------------------------------ the API

def test_the_api_answers_the_caption_and_404s_for_an_unknown_saved_video(client, youtube, llm):
    answer = client.post("/videos/saved/30/caption")
    assert answer.status_code == 200
    assert answer.json()["caption"] == GOOD_CAPTION
    assert client.post("/videos/saved/999/caption").status_code == 404


def test_the_api_says_plainly_when_the_caption_cant_be_written(client, youtube, monkeypatch):
    fake = FakeLLM(ContentLLMError("boom"))
    monkeypatch.setattr(video_captions, "ContentLLM", lambda _config: fake)
    monkeypatch.setattr(video_captions, "load_content_config", lambda: SimpleNamespace(azure=None))
    answer = client.post("/videos/saved/30/caption")
    assert answer.status_code == 502
    assert answer.json()["detail"].startswith("The AI model couldn't write a caption")


def test_a_video_is_marked_posted_only_once_the_director_approved_its_caption(client, db):
    """The caption it is posted with is the approved one (tests/test_video_reviews.py goes through the approval)."""
    answer = client.post("/videos/saved/30/mark-posted", json={"post_url": None, "caption": "  My edited caption  "})
    assert answer.status_code == 409
    assert "once the Director approves its caption" in answer.json()["detail"]
    with db() as s:
        assert s.query(AuditLog).filter_by(action="mark_video_posted").count() == 0
