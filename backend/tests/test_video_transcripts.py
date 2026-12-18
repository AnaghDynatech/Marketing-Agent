"""What is said in a video when YouTube's subtitles can't be read: the pacing of subtitle requests in a run
(video_agent/transcripts.py SubtitleGate), the fallback to the video's sound (keep_transcript, video_agent/speech.py)
and its settings.

No real database, network, YouTube or model: an in-memory SQLite database stands in for Postgres, YouTube's
subtitles, yt-dlp and the speech-to-text model are fakes, and any network connection other than loopback fails the
test.
"""
from __future__ import annotations

import contextlib
import socket
from pathlib import Path
from types import SimpleNamespace

import httpx
import openai
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, VideoTranscript
from research_agent.fetchers._http import FetchError
from video_agent import speech, transcripts
from video_agent.subtitles import Subtitles, SubtitlesBlocked

URL = "https://www.youtube.com/watch?v=AAAAAAAAAAA"
SAID = "Fabric Real-Time Intelligence now reads events from Azure Event Grid."
HEARD = "Welcome. Today we show the new Fabric data agent."


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Any connection other than loopback fails the test."""
    real_connect = socket.socket.connect

    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"test tried to reach the network: {address!r}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)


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

    monkeypatch.setattr(transcripts, "get_session", get_session)
    return get_session


class Fake:
    """Stands in for YouTube's subtitles or the speech-to-text: answers each call with `result`, counts the calls."""

    def __init__(self, result):
        self.result, self.calls = result, 0

    def __call__(self, url):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def sound(monkeypatch):
    """Speech-to-text switched on, answering with HEARD."""
    fake = Fake(HEARD)
    monkeypatch.setattr(speech, "enabled", lambda: True)
    monkeypatch.setattr(speech, "transcribe", fake)
    return fake


def _rows(db) -> list[tuple]:
    with db() as s:
        return [(r.video_url, r.has_transcript, r.transcript_text) for r in s.query(VideoTranscript).all()]


# ---------------------------------------------------------------------------- one run's subtitle requests

class Clock:
    def __init__(self):
        self.now, self.slept = 100.0, []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(round(seconds, 3))
        self.now += seconds


def test_subtitle_requests_of_a_run_are_paced(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(transcripts, "time", clock)
    youtube = Fake(Subtitles(True, SAID, "en"))
    monkeypatch.setattr(transcripts, "fetch_subtitles", youtube)
    gate = transcripts.SubtitleGate(pause=2)
    gate.fetch(URL)
    clock.now += 0.5  # the next video was ready half a second later
    gate.fetch(URL)
    clock.now += 5  # and the one after that, well after the pause
    gate.fetch(URL)
    assert youtube.calls == gate.asked == 3
    assert clock.slept == [1.5]


def test_the_default_pause_is_the_module_setting(monkeypatch):
    monkeypatch.setattr(transcripts, "SUBTITLE_PAUSE_SECONDS", 7)
    assert transcripts.SubtitleGate().pause == 7


def test_after_youtube_refuses_one_no_further_subtitle_request_is_sent(monkeypatch):
    youtube = Fake(SubtitlesBlocked("YouTube is blocking subtitle requests from this computer for now"))
    monkeypatch.setattr(transcripts, "fetch_subtitles", youtube)
    gate = transcripts.SubtitleGate(pause=0)
    with pytest.raises(SubtitlesBlocked):
        gate.fetch(URL)
    with pytest.raises(SubtitlesBlocked, match="not asked, as YouTube refused subtitles earlier in this run"):
        gate.fetch(URL)
    assert youtube.calls == gate.asked == 1
    assert "blocking subtitle requests" in gate.blocked


def test_another_subtitle_problem_does_not_stop_the_run_asking(monkeypatch):
    youtube = Fake(FetchError("subtitles could not be read: connection reset"))
    monkeypatch.setattr(transcripts, "fetch_subtitles", youtube)
    gate = transcripts.SubtitleGate(pause=0)
    for _ in range(2):
        with pytest.raises(FetchError):
            gate.fetch(URL)
    assert youtube.calls == 2 and gate.blocked is None


# --------------------------------------------------------------------------- the fallback to the sound

def test_subtitles_found_are_used_and_the_sound_is_not_read(db, monkeypatch, sound):
    monkeypatch.setattr(transcripts, "fetch_subtitles", Fake(Subtitles(True, SAID, "en")))
    said = transcripts.keep_transcript(URL, 95)
    assert (said.text, said.source) == (SAID, transcripts.SUBTITLES)
    assert sound.calls == 0


def test_without_subtitles_the_sound_is_read_and_stored_once(db, monkeypatch, sound):
    youtube = Fake(Subtitles(False))
    monkeypatch.setattr(transcripts, "fetch_subtitles", youtube)
    first = transcripts.keep_transcript(URL, 95)
    assert (first.available, first.text, first.source) == (True, HEARD, transcripts.SOUND)
    assert first.note == "YouTube has no subtitles for it"
    again = transcripts.keep_transcript(URL, 95)
    assert (again.text, again.source) == (HEARD, transcripts.STORED)
    assert youtube.calls == sound.calls == 1
    assert _rows(db) == [(URL, True, HEARD)]


def test_when_youtube_refuses_subtitles_the_sound_is_read_instead(db, monkeypatch, sound):
    monkeypatch.setattr(transcripts, "fetch_subtitles", Fake(SubtitlesBlocked("YouTube is blocking subtitle requests")))
    said = transcripts.keep_transcript(URL, 95, gate=transcripts.SubtitleGate(pause=0))
    assert (said.text, said.source) == (HEARD, transcripts.SOUND)
    assert "YouTube's subtitles couldn't be read (YouTube is blocking subtitle requests)" in said.note
    assert _rows(db) == [(URL, True, HEARD)]


def test_after_a_refusal_in_the_run_youtube_is_not_asked_and_the_sound_is_read(db, monkeypatch, sound):
    youtube = Fake(SubtitlesBlocked("YouTube is blocking subtitle requests"))
    monkeypatch.setattr(transcripts, "fetch_subtitles", youtube)
    gate = transcripts.SubtitleGate(pause=0)
    transcripts.keep_transcript(URL, gate=gate)
    other = transcripts.keep_transcript("https://www.youtube.com/watch?v=BBBBBBBBBBB", gate=gate)
    assert other.text == HEARD
    assert youtube.calls == 1 and sound.calls == 2


def test_refused_and_no_sound_either_raises_both_reasons_and_stores_nothing(db, monkeypatch, sound):
    monkeypatch.setattr(transcripts, "fetch_subtitles", Fake(SubtitlesBlocked("YouTube is blocking subtitle requests")))
    sound.result = FetchError("its sound couldn't be downloaded: timed out")
    with pytest.raises(FetchError, match=r"couldn't be read \(YouTube is blocking.*\), and its sound couldn't be"):
        transcripts.keep_transcript(URL)
    assert _rows(db) == []


def test_no_subtitles_and_no_sound_is_said_and_the_fact_is_stored(db, monkeypatch, sound):
    monkeypatch.setattr(transcripts, "fetch_subtitles", Fake(Subtitles(False)))
    sound.result = FetchError("speech-to-text failed: quota")
    said = transcripts.keep_transcript(URL)
    assert said.available is False
    assert said.note == "YouTube has no subtitles for it, and speech-to-text failed: quota"
    assert _rows(db) == [(URL, False, None)]


def test_a_silent_video_counts_as_no_transcript(db, monkeypatch, sound):
    monkeypatch.setattr(transcripts, "fetch_subtitles", Fake(Subtitles(False)))
    sound.result = ""
    said = transcripts.keep_transcript(URL)
    assert said.available is False and said.note.endswith("and nothing is said in its sound")


def test_a_stored_no_subtitles_is_read_from_the_sound_without_asking_youtube(db, monkeypatch, sound):
    with db() as s:
        s.add(VideoTranscript(video_url=URL, video_id="AAAAAAAAAAA", has_transcript=False))
    youtube = Fake(Subtitles(True, SAID, "en"))
    monkeypatch.setattr(transcripts, "fetch_subtitles", youtube)
    assert transcripts.keep_transcript(URL).text == HEARD
    assert youtube.calls == 0
    assert _rows(db) == [(URL, True, HEARD)]


def test_with_speech_to_text_off_a_stored_no_subtitles_is_the_answer(db, monkeypatch):
    with db() as s:
        s.add(VideoTranscript(video_url=URL, video_id="AAAAAAAAAAA", has_transcript=False))
    youtube = Fake(Subtitles(True, SAID, "en"))
    monkeypatch.setattr(transcripts, "fetch_subtitles", youtube)
    said = transcripts.keep_transcript(URL)
    assert (said.available, said.source) == (False, transcripts.STORED)
    assert youtube.calls == 0


def test_with_speech_to_text_off_a_refusal_is_raised(db, monkeypatch):
    assert speech.enabled() is False  # the tests' settings (conftest.py)
    monkeypatch.setattr(transcripts, "fetch_subtitles", Fake(SubtitlesBlocked("YouTube is blocking")))
    with pytest.raises(SubtitlesBlocked):
        transcripts.keep_transcript(URL)


# --------------------------------------------------------------------------------- speech-to-text settings

def _env(monkeypatch, file: dict, **env):
    for name in (speech.DEPLOYMENT_ENV, speech.ENDPOINT_ENV, speech.API_KEY_ENV, "AZURE_OPENAI_ENDPOINT",
                 "AZURE_OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(speech, "dotenv_values", lambda path: file)


MAIN = {"AZURE_OPENAI_ENDPOINT": "https://main.example/openai/v1", "AZURE_OPENAI_API_KEY": "main-key"}


def test_speech_to_text_uses_the_main_resource_unless_told_otherwise(monkeypatch):
    _env(monkeypatch, {**MAIN, speech.DEPLOYMENT_ENV: " gpt-4o-mini-transcribe "})
    expected = speech.SpeechConfig("https://main.example/openai/v1", "main-key", "gpt-4o-mini-transcribe")
    assert speech.config() == expected
    _env(monkeypatch, {**MAIN, speech.DEPLOYMENT_ENV: "whisper", speech.ENDPOINT_ENV: "https://other.example/openai/v1",
                       speech.API_KEY_ENV: "other-key"})
    assert speech.config() == speech.SpeechConfig("https://other.example/openai/v1", "other-key", "whisper")


def test_speech_to_text_is_off_without_a_deployment_and_the_environment_wins(monkeypatch):
    _env(monkeypatch, MAIN)
    assert speech.config() is None and speech.enabled() is False
    _env(monkeypatch, {**MAIN, speech.DEPLOYMENT_ENV: "whisper"}, **{speech.DEPLOYMENT_ENV: ""})
    assert speech.config() is None  # an empty variable in the environment switches it off (the tests do)
    _env(monkeypatch, MAIN, **{speech.DEPLOYMENT_ENV: "gpt-4o-transcribe"})
    assert speech.config().deployment == "gpt-4o-transcribe"


# ------------------------------------------------------------------------------------- reading the sound

class FakeYDL:
    """Stands in for yt_dlp.YoutubeDL: writes a small sound file where it was asked to."""

    duration = 95
    error: Exception | None = None
    options: dict = {}

    def __init__(self, options):
        FakeYDL.options = options

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download):
        assert download is False
        return {"duration": FakeYDL.duration}

    def process_ie_result(self, info, download):
        if FakeYDL.error:
            raise FakeYDL.error
        path = Path(FakeYDL.options["outtmpl"].replace("%(ext)s", "m4a"))
        path.write_bytes(b"sound")
        return {"requested_downloads": [{"filepath": str(path)}]}


@pytest.fixture
def model(monkeypatch):
    """Speech-to-text on, yt-dlp and the model faked. `model.sent`: what the model was given."""
    _env(monkeypatch, {**MAIN, speech.DEPLOYMENT_ENV: "gpt-4o-mini-transcribe"})
    FakeYDL.duration, FakeYDL.error = 95, None
    monkeypatch.setattr(speech.yt_dlp, "YoutubeDL", FakeYDL)
    state = SimpleNamespace(sent=[], answer=SimpleNamespace(text=f"  {HEARD}  "), clients=[])

    def create(model, file):
        state.sent.append((model, Path(file.name), file.read()))
        if isinstance(state.answer, Exception):
            raise state.answer
        return state.answer

    def client(**kwargs):
        state.clients.append(kwargs)
        return SimpleNamespace(audio=SimpleNamespace(transcriptions=SimpleNamespace(create=create)))

    monkeypatch.setattr(speech, "OpenAI", client)
    return state


def test_the_sound_alone_is_downloaded_turned_into_text_and_deleted(model):
    assert speech.transcribe(URL) == HEARD
    assert FakeYDL.options["format"].startswith("ba")  # sound only
    deployment, path, data = model.sent[0]
    assert (deployment, data) == ("gpt-4o-mini-transcribe", b"sound")
    assert not path.exists() and not path.parent.exists()  # nothing is kept
    assert model.clients == [{"base_url": "https://main.example/openai/v1", "api_key": "main-key",
                              "timeout": speech.TIMEOUT_SECONDS}]


def test_a_long_video_is_not_turned_into_text(model):
    FakeYDL.duration = speech.MAX_SECONDS + 60
    with pytest.raises(FetchError, match="too long to turn into text"):
        speech.transcribe(URL)
    assert model.sent == []


def test_problems_reading_the_sound_are_plain_fetch_errors(model):
    model.answer = openai.APIConnectionError(request=httpx.Request("POST", "https://fake.example"))
    with pytest.raises(FetchError, match="^speech-to-text failed: Connection error"):
        speech.transcribe(URL)
    FakeYDL.error = speech.yt_dlp.utils.DownloadError("ERROR: [youtube] AAAAAAAAAAA: Video unavailable")
    with pytest.raises(FetchError, match="^its sound couldn't be downloaded: Video unavailable"):
        speech.transcribe(URL)
    FakeYDL.error = KeyError("requested_downloads")
    with pytest.raises(FetchError, match=r"^its sound couldn't be turned into text \(KeyError\)"):
        speech.transcribe(URL)


def test_without_settings_nothing_is_downloaded(monkeypatch):
    _env(monkeypatch, MAIN)
    monkeypatch.setattr(speech.yt_dlp, "YoutubeDL", None)  # would fail if used
    with pytest.raises(FetchError, match="speech-to-text isn't set up"):
        speech.transcribe(URL)
