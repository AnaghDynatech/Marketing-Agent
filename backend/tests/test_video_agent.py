"""The Video Agent (video_agent/agent.py), the YouTube Data API reader (video_agent/youtube.py) and the subtitles
reader (video_agent/subtitles.py).

Mocks only: YouTube, the model and every database function are replaced in memory. No database is created or used,
and no YouTube Data API key or quota is used.
"""
from __future__ import annotations

import dataclasses

import contextlib
import json
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import openai
import pytest
import requests
from youtube_transcript_api._errors import IpBlocked, TranscriptsDisabled

from research_agent.config import AzureOpenAIConfig, ResearchConfig
from research_agent.fetchers._http import FetchError
from research_agent.models import Source
from video_agent import agent, subtitles, transcripts, youtube
from video_agent.subtitles import Subtitles, SubtitlesBlocked
from video_agent.youtube import ChannelVideo, VideoDetails, YouTubeAccessError

NOW = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)
AZURE = AzureOpenAIConfig("https://fake.example/openai/v1", "fake", "fake-deployment", None, "low")
CONFIG = ResearchConfig(topics_per_run=10, candidates_per_source=5, max_candidates_to_llm=60,
                        request_timeout_seconds=15, transcript_excerpt_chars=1500, azure=AZURE)
DOWN = openai.APIConnectionError(request=httpx.Request("POST", "https://fake.example"))

AZURE_CHANNEL = Source("video", "Azure (our name)", "https://www.youtube.com/@MicrosoftAzure", "IT", True, 3)
FABRIC_BLOG = Source("blog", "Microsoft Fabric", "https://fabric.example/blog/", "IT", True, 1)
OWN_ID = "UCownownownownownownown"
KEY = "test-key-not-real-123"


@pytest.fixture(autouse=True)
def _no_transcript_store():
    """No stored transcripts, nothing stored, no pause between subtitle requests (the database is never touched)."""
    with patch.object(transcripts, "stored_transcript", lambda url: None), \
            patch.object(transcripts, "_store", lambda url, seconds, transcript: None), \
            patch.object(transcripts, "SUBTITLE_PAUSE_SECONDS", 0):
        yield


@pytest.fixture(autouse=True)
def _log_dir(tmp_path):
    """Every test uses its own process-log folder, never backend/video_agent_logs."""
    with patch.object(agent, "LOG_DIR", tmp_path), patch.object(agent, "BACKEND_DIR", tmp_path):
        yield tmp_path


def video(vid: str, title: str | None = None, hours: int = 1, description: str = "What the video shows.") -> ChannelVideo:
    return ChannelVideo(vid, f"https://www.youtube.com/watch?v={vid}", title or f"Video {vid}", description,
                        NOW - timedelta(hours=hours), "Microsoft Azure")


def verdicts_response(input_text: str):
    """The judge's answer: every video in scope unless its title has OUT in it; a title with STORY in it is a
    customer story about Fabric (the model says in scope, the kind of video leaves it out)."""
    verdicts = []
    for i, title in re.findall(r"\[id: (\d+)\]\ntitle: (.*)", input_text):
        out = "OUT" in title
        story = "STORY" in title
        verdicts.append({"id": int(i), "in_scope": not out, "pillar": "none" if out else "Data & BI",
                         "products": [] if out else ["Fabric"], "excluded_area": "none",
                         "video_kind": "customer story" if story else "product update",
                         "reason": "Not a Dynatech product." if out else "A customer runs Fabric." if story
                         else "About Fabric."})
    call = SimpleNamespace(type="function_call", name="submit_verdicts", arguments=json.dumps({"verdicts": verdicts}))
    return SimpleNamespace(output=[call])


# ================================================================================ reading YouTube (Data API)

class Answer:
    """A fake Data API answer."""

    def __init__(self, body=None, status: int = 200):
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError("not JSON")
        return self._body


def fake_api(answers: dict):
    """A stand-in for requests.get that answers by endpoint (channels, playlistItems, videos) and records each call."""
    calls = []

    def get(url, params, timeout):
        endpoint = url.rsplit("/", 1)[1]
        calls.append((endpoint, dict(params)))
        answer = answers[endpoint]
        if isinstance(answer, Exception):
            raise answer
        return answer(params) if callable(answer) else answer

    return get, calls


CHANNEL = Answer({"items": [{"id": OWN_ID, "snippet": {"title": "Microsoft Azure"},
                             "contentDetails": {"relatedPlaylists": {"uploads": "UUownuploads"}}}]})
UPLOADS = Answer({"items": [
    {"snippet": {"title": "Fabric billing explained", "description": "How Fabric capacity billing works."},
     "contentDetails": {"videoId": "AAAAAAAAAAA", "videoPublishedAt": "2026-12-07T10:00:00Z"}},
    {"snippet": {"title": "Private video", "description": "This video is private."},
     "contentDetails": {"videoId": "PPPPPPPPPPP"}},  # private: no publish time, never listed
    {"snippet": {"title": "Copilot Studio in 60 seconds", "description": ""},
     "contentDetails": {"videoId": "BBBBBBBBBBB", "videoPublishedAt": "2026-12-08T04:00:00Z"}},
]})


def _client():
    return youtube.YouTubeClient(KEY, 15)


def test_a_channel_and_its_newest_uploads_come_from_the_data_api_in_two_calls():
    get, calls = fake_api({"channels": CHANNEL, "playlistItems": UPLOADS})
    client = _client()
    with patch.object(youtube.requests, "get", get):
        first, short = client.channel_videos(AZURE_CHANNEL)
    assert calls == [
        ("channels", {"part": "snippet,contentDetails", "forHandle": "@MicrosoftAzure", "key": KEY}),
        # The channel's list of regular videos (UULF...), never its uploads list (UU...) with the Shorts in it.
        ("playlistItems", {"part": "snippet,contentDetails", "playlistId": "UULFownuploads",
                           "maxResults": youtube.UPLOADS_PER_CHANNEL, "key": KEY}),
    ]
    assert client.calls == 2  # 2 quota units
    assert (first.video_id, first.url, first.title) == (
        "AAAAAAAAAAA", "https://www.youtube.com/watch?v=AAAAAAAAAAA", "Fabric billing explained")
    assert first.description == "How Fabric capacity billing works."
    assert first.published_at == datetime(2026, 12, 7, 10, tzinfo=timezone.utc)
    assert first.channel == "Microsoft Azure"  # YouTube's name for the channel, not the source's name
    assert (short.video_id, short.description) == ("BBBBBBBBBBB", "")


@pytest.mark.parametrize("url, query", [
    ("https://www.youtube.com/@MicrosoftAzure", {"forHandle": "@MicrosoftAzure"}),
    ("https://www.youtube.com/@MicrosoftAzure/videos", {"forHandle": "@MicrosoftAzure"}),
    (f"https://www.youtube.com/channel/{OWN_ID}", {"id": OWN_ID}),
    ("https://www.youtube.com/user/mscloudos/custom", {"forUsername": "mscloudos"}),
])
def test_the_channel_is_looked_up_from_the_sources_link(url, query):
    assert youtube.channel_query(url) == query


def test_a_link_the_api_cannot_look_up_is_an_error_not_a_guess():
    with pytest.raises(FetchError, match="@handle or /channel/ link"):
        youtube.channel_query("https://www.youtube.com/c/SomeName")


def test_an_unknown_channel_and_a_channel_without_public_uploads_are_errors():
    get, _ = fake_api({"channels": Answer({"items": []})})
    with patch.object(youtube.requests, "get", get), pytest.raises(FetchError, match="no channel for this link"):
        _client().channel_videos(AZURE_CHANNEL)
    get, _ = fake_api({"channels": CHANNEL, "playlistItems": Answer({"items": []})})
    with patch.object(youtube.requests, "get", get), pytest.raises(FetchError, match="no public regular videos"):
        _client().channel_videos(AZURE_CHANNEL)


def test_shorts_are_never_read_a_channel_with_only_shorts_is_an_error_not_a_fallback_to_all_uploads():
    """Marketing team: video posts are regular YouTube videos only. YouTube answers playlistNotFound when a channel
    has no list of regular videos (only Shorts, or nothing): the channel is reported, the uploads list is not read."""
    not_found = Answer({"error": {"code": 404, "errors": [{"reason": "playlistNotFound"}]}}, status=404)
    get, calls = fake_api({"channels": CHANNEL, "playlistItems": not_found})
    with patch.object(youtube.requests, "get", get), pytest.raises(FetchError) as caught:
        _client().channel_videos(AZURE_CHANNEL)
    assert str(caught.value) == "the channel has no public regular videos (Shorts are not read)"
    assert not isinstance(caught.value, youtube.YouTubeAccessError)  # one channel, not the whole run
    assert [c[1].get("playlistId") for c in calls if c[0] == "playlistItems"] == ["UULFownuploads"]


@pytest.mark.parametrize("uploads, regular", [("UUownuploads", "UULFownuploads"), ("UUabc_-123", "UULFabc_-123")])
def test_the_list_of_regular_videos_sits_next_to_the_uploads_list(uploads, regular):
    assert youtube.regular_videos_playlist(uploads) == regular


def test_an_uploads_list_of_an_unknown_shape_is_an_error_not_a_guess():
    with pytest.raises(FetchError, match="without Shorts"):
        youtube.regular_videos_playlist("PLsomeplaylist")


def test_lengths_and_full_descriptions_come_in_one_call_for_up_to_50_videos():
    def videos(params):
        items = [{"id": "AAAAAAAAAAA", "snippet": {"description": "Full text.", "liveBroadcastContent": "none"},
                  "contentDetails": {"duration": "PT2M5S"}},
                 {"id": "UPCOMING000", "snippet": {"description": "", "liveBroadcastContent": "upcoming"},
                  "contentDetails": {"duration": "P0D"}}]
        return Answer({"items": [i for i in items if i["id"] in params["id"].split(",")]})

    get, calls = fake_api({"videos": videos})
    client = _client()
    with patch.object(youtube.requests, "get", get):
        out = client.details(["AAAAAAAAAAA", "UPCOMING000", "REMOVED0000"])
        assert calls == [("videos", {"part": "snippet,contentDetails", "id": "AAAAAAAAAAA,UPCOMING000,REMOVED0000",
                                     "key": KEY})]
        assert out == {"AAAAAAAAAAA": VideoDetails(125, "Full text.", "none"),
                       "UPCOMING000": VideoDetails(None, "", "upcoming")}  # a removed video is missing
        client.details([f"V{i:010d}" for i in range(51)])
    assert client.calls == 3  # 51 ids = 2 more calls


@pytest.mark.parametrize("value, seconds", [
    ("PT45S", 45), ("PT2M5S", 125), ("PT3M", 180), ("PT1H0M7S", 3607), ("P1DT1S", 86401), ("", None), ("soon", None),
])
def test_iso_durations_are_read_as_seconds(value, seconds):
    assert youtube.parse_duration(value) == seconds


@pytest.mark.parametrize("status, body, error, text", [
    (400, {"error": {"code": 400, "message": "API key not valid.", "errors": [{"reason": "badRequest"}],
                     "details": [{"reason": "API_KEY_INVALID"}]}}, YouTubeAccessError, "key is not valid"),
    (403, {"error": {"errors": [{"reason": "quotaExceeded"}]}}, YouTubeAccessError, "daily quota"),
    (403, {"error": {"errors": [{"reason": "accessNotConfigured"}]}}, YouTubeAccessError, "not enabled"),
    (404, {"error": {"errors": [{"reason": "playlistNotFound"}]}}, FetchError, "HTTP 404 (playlistNotFound)"),
    (500, None, FetchError, "HTTP 500"),
])
def test_api_errors_are_plain_sentences_and_key_or_quota_problems_stop_the_run(status, body, error, text):
    get, _ = fake_api({"channels": Answer(body, status)})
    with patch.object(youtube.requests, "get", get), pytest.raises(FetchError) as caught:
        _client().channel_videos(AZURE_CHANNEL)
    assert type(caught.value) is error and text in str(caught.value)


def test_the_api_key_never_shows_in_an_error():
    leak = requests.ConnectionError(f"Max retries exceeded with url: /youtube/v3/channels?key={KEY}")
    get, _ = fake_api({"channels": leak})
    with patch.object(youtube.requests, "get", get), pytest.raises(FetchError) as caught:
        _client().channel_videos(AZURE_CHANNEL)
    assert str(caught.value) == "the YouTube Data API couldn't be reached (ConnectionError)"
    assert caught.value.__cause__ is None and caught.value.__suppress_context__  # the URL isn't chained either


def test_the_key_comes_from_the_environment_or_from_backend_env(monkeypatch):
    monkeypatch.delenv(youtube.API_KEY_ENV, raising=False)
    with patch.object(youtube, "dotenv_values", lambda path: {}):
        assert youtube.api_key() is None
    with patch.object(youtube, "dotenv_values", lambda path: {youtube.API_KEY_ENV: " from-file "}):
        assert youtube.api_key() == "from-file"  # added to .env after the backend started: no restart needed
    monkeypatch.setenv(youtube.API_KEY_ENV, "from-env")
    assert youtube.api_key() == "from-env"


def test_subtitles_are_joined_into_one_text():
    raw = [{"text": " Hello and welcome. ", "start": 0.0, "duration": 2.5}, {"text": "\n", "start": 2.5, "duration": 0.5},
           {"text": "Today: Fabric billing.", "start": 3.0, "duration": 3.25}]
    with patch.object(subtitles, "YouTubeTranscriptApi") as api:
        api.return_value.fetch.return_value = SimpleNamespace(to_raw_data=lambda: raw, language_code="en")
        result = subtitles.fetch_subtitles("https://www.youtube.com/shorts/BBBBBBBBBBB")
    api.return_value.fetch.assert_called_once_with("BBBBBBBBBBB")
    assert result == Subtitles(True, "Hello and welcome. Today: Fabric billing.", "en")


def test_no_captions_is_a_fact_and_a_blocked_request_is_an_error():
    with patch.object(subtitles, "YouTubeTranscriptApi") as api:
        api.return_value.fetch.side_effect = TranscriptsDisabled("AAAAAAAAAAA")
        assert subtitles.fetch_subtitles("https://www.youtube.com/watch?v=AAAAAAAAAAA").available is False
        api.return_value.fetch.side_effect = ConnectionError("connection reset\n\nLong advice from the library...")
        with pytest.raises(FetchError, match=r"^subtitles could not be read: connection reset$"):
            subtitles.fetch_subtitles("https://www.youtube.com/watch?v=AAAAAAAAAAA")
        api.return_value.fetch.side_effect = IpBlocked("AAAAAAAAAAA")
        with pytest.raises(SubtitlesBlocked, match="YouTube is blocking subtitle requests from this computer"):
            subtitles.fetch_subtitles("https://www.youtube.com/watch?v=AAAAAAAAAAA")


# ========================================================================== what the judge reads about a video

def _judge_item(v, subs):
    def fetch(url):
        if isinstance(subs, Exception):
            raise subs
        return subs

    with patch.object(transcripts, "fetch_subtitles", fetch):
        return agent.judge_item(v)


def test_the_judge_reads_the_subtitles_and_the_youtube_description_but_not_the_channel_name():
    item = _judge_item(video("AAAAAAAAAAA", "Fabric tips", description="Fabric in 2 minutes."),
                       Subtitles(True, "Spoken words about Fabric.", "en"))
    assert item.title == "Fabric tips"
    assert item.fields == [("subtitles", "Spoken words about Fabric."), ("YouTube description", "Fabric in 2 minutes.")]


@pytest.mark.parametrize("subs, said", [
    (Subtitles(False), "(YouTube has no subtitles for this video)"),
    (FetchError("blocked"), "(the subtitles couldn't be read)"),
])
def test_without_subtitles_the_judge_is_told_so_and_reads_the_description(subs, said):
    item = _judge_item(video("AAAAAAAAAAA", "Fabric tips", description=""), subs)
    assert item.fields == [("subtitles", said), ("YouTube description", "(no description)")]


def test_when_youtube_has_no_subtitles_the_judge_reads_the_sound_turned_into_text():
    with patch.object(agent.transcripts.speech, "enabled", lambda: True), \
            patch.object(agent.transcripts.speech, "transcribe", lambda url: "Heard about Fabric."):
        item = _judge_item(video("AAAAAAAAAAA", "Fabric tips", description="d"), Subtitles(False))
    assert item.fields == [("what is said (its sound, turned into text)", "Heard about Fabric."),
                           ("YouTube description", "d")]


def test_very_long_subtitles_and_descriptions_are_cut_and_say_so():
    item = _judge_item(video("AAAAAAAAAAA", description="d" * 5000), Subtitles(True, "word " * 2000, "en"))
    subs, desc = item.fields[0][1], item.fields[1][1]
    assert subs.endswith("[... the rest was cut]") and len(subs) < agent.SUBTITLE_CHARS_FOR_JUDGE + 30
    assert desc.endswith("[... the rest was cut]") and len(desc) < agent.DESCRIPTION_CHARS_FOR_JUDGE + 30


# ============================================================================================= the whole run

class FakeYouTube:
    """Stands in for YouTubeClient. durations: seconds by video id (default 60); None = upcoming (no length yet);
    "missing" = YouTube gives no details (private or removed)."""

    def __init__(self, feed, durations, channel_error=None, details_error=None):
        self.feed, self.durations = feed, durations
        self.channel_error, self.details_error = channel_error, details_error
        self.calls = 0
        self.read: list[str] = []
        self.lengths: list[str] = []

    def channel_videos(self, source):
        self.calls += 2
        self.read.append(source.url)
        if self.channel_error:
            raise self.channel_error
        return list(self.feed)

    def details(self, ids):
        self.calls += 1
        self.lengths.extend(ids)
        if self.details_error:
            raise self.details_error
        out = {}
        for i in ids:
            seconds = self.durations.get(i, 60)
            if seconds != "missing":
                out[i] = VideoDetails(seconds, f"Full description of {i}.", "upcoming" if seconds is None else "none")
        return out


def _run(count=3, sources=(AZURE_CHANNEL, FABRIC_BLOG), feed=(), checked=(), durations=None, lock=True,
         judge_down=False, write_fails=False, industry_id=1, key="fake-key", channel_error=None, details_error=None,
         subs=None):
    yt = FakeYouTube(feed, durations or {}, channel_error, details_error)
    calls = SimpleNamespace(read=yt.read, lengths=yt.lengths, saved=[], records=[], writes=0, judged=[],
                            judged_input=[], model_calls=0, youtube=yt)

    @contextlib.contextmanager
    def run_lock(industry):
        yield lock

    def write(industry, iid, user_id, decisions):
        calls.writes += 1
        if write_fails:
            raise RuntimeError("database down")
        kept = []
        for d in decisions:
            calls.records.append((d.video.video_id, d.decision, user_id))
            if d.decision == "saved":
                calls.saved.append((d.video.video_id, d.duration))
                kept.append({"id": len(calls.saved), "video_id": d.video.video_id, "title": d.video.title})
        return kept

    def create(**kwargs):
        calls.model_calls += 1
        assert kwargs["tools"][0]["name"] == "submit_verdicts"  # the judge is the only model call
        if judge_down:
            raise DOWN
        calls.judged.append(re.findall(r"title: (.*)", kwargs["input"]))
        calls.judged_input.append(kwargs["input"])
        return verdicts_response(kwargs["input"])

    with contextlib.ExitStack() as st:
        st.enter_context(patch.object(agent, "_now", lambda: NOW))  # the tests' clock (the 20-day limit)
        st.enter_context(patch.object(agent, "_run_lock", run_lock))
        st.enter_context(patch.object(agent, "_industry_id", lambda industry: industry_id))
        st.enter_context(patch.object(agent, "load_sources", lambda config, industry: list(sources)))
        st.enter_context(patch.object(agent, "youtube_api_key", lambda: key))
        st.enter_context(patch.object(agent, "YouTubeClient", lambda k, timeout: yt))
        st.enter_context(patch.object(agent, "_already_checked", lambda iid, ids: {i for i in ids if i in checked}))
        said = subs or (lambda url: Subtitles(True, "Spoken words.", "en"))
        st.enter_context(patch.object(transcripts, "fetch_subtitles", said))
        st.enter_context(patch.object(agent, "_write", write))
        client = st.enter_context(patch("research_agent.llm_client.OpenAI"))
        client.return_value.responses.create.side_effect = create
        result = agent.run_video_agent(CONFIG, "IT", count=count, user_id=7)
    return result, calls


class RefusingYouTube:
    """YouTube's subtitles: refused from the first request on. Counts the requests."""

    def __init__(self):
        self.calls = 0

    def __call__(self, url):
        self.calls += 1
        raise SubtitlesBlocked("YouTube is blocking subtitle requests from this computer for now")


def test_after_youtube_refuses_subtitles_a_run_asks_no_more_and_says_so(_log_dir):
    youtube = RefusingYouTube()
    feed = [video(f"IN00000000{i}", f"Fabric tips {i}", hours=i) for i in range(1, 5)]
    result, calls = _run(count=1, feed=feed, subs=youtube)
    assert youtube.calls == 1  # 4 videos, one request: none after the refusal
    assert any("YouTube refused subtitle requests during this run" in w and "title and YouTube description only" in w
               for w in result.warnings)
    assert "subtitles: (the subtitles couldn't be read)" in calls.judged_input[0]
    text = (_log_dir.parent / result.log_file).read_text(encoding="utf-8")
    assert "Speech-to-text is off (AZURE_OPENAI_TRANSCRIBE_DEPLOYMENT is not set in backend/.env)" in text
    assert "not asked, as YouTube refused subtitles earlier in this run" in text
    assert "YouTube subtitle requests in this run: 1 (YouTube refused one:" in text


def test_with_speech_to_text_on_a_refused_video_is_judged_from_its_sound(_log_dir):
    youtube = RefusingYouTube()
    feed = [video("IN000000001", "Fabric tips", hours=1), video("IN000000002", "Power Apps short", hours=2)]
    with patch.object(agent.speech, "config", lambda: agent.speech.SpeechConfig("e", "k", "gpt-4o-mini-transcribe")), \
            patch.object(agent.transcripts.speech, "transcribe", lambda url: "Heard: " + url[-11:]):
        result, calls = _run(count=1, feed=feed, subs=youtube)
    assert youtube.calls == 1
    assert "what is said (its sound, turned into text): Heard: IN000000001" in calls.judged_input[0]
    assert "what is said (its sound, turned into text): Heard: IN000000002" in calls.judged_input[0]
    assert any("judged from their sound, turned into text" in w for w in result.warnings)
    text = (_log_dir.parent / result.log_file).read_text(encoding="utf-8")
    assert "its sound is turned into text (speech-to-text deployment 'gpt-4o-mini-transcribe')" in text
    assert "its sound was turned into text instead (18 characters" in text


FEED_VIDEOS = [
    video("OLD00000000", "Fabric from last month", hours=30),
    video("IN000000001", "Fabric tips", hours=1),
    video("GPU00000000", "New GPU nodes for AI", hours=2),
    video("LONG0000000", "Power BI deep dive", hours=3),
    video("OUT00000000", "Xbox news OUT", hours=4),
    video("IN000000002", "Copilot Studio in 60 seconds", hours=5),
    video("IN000000003", "Power Apps short", hours=6),
]


def test_a_run_keeps_the_newest_short_in_scope_videos_up_to_the_number_asked_for():
    result, calls = _run(count=2, feed=FEED_VIDEOS, durations={"LONG0000000": 600, "IN000000002": 175})
    assert calls.read == [AZURE_CHANNEL.url]  # only the YouTube source is read, never the blog
    assert calls.saved == [("IN000000001", 60), ("IN000000002", 175)]  # newest first; 2:55 is short enough
    assert result.status == "ok" and result.message == "Saved 2 videos, left out 3."
    assert [(x["title"], x["reason"]) for x in result.left_out] == [
        ("New GPU nodes for AI", "Hardware (CPU, GPU, chips, Azure Cobalt-type topics): 'GPU' in the title"),
        ("Power BI deep dive", "Longer than 3 minutes (10:00)"),
        ("Xbox news OUT", "Not a Dynatech product."),
    ]
    # The title check is free and comes first: the GPU video's length is never asked for.
    assert "GPU00000000" not in calls.lengths
    # YouTube Data API: the channel and its uploads (2 calls), then one call for the batch's lengths.
    assert result.youtube_api_calls == 3
    # One judge call for the batch, only for the videos that are short enough, and no other model call. It reads
    # the full description from the Data API's videos.list.
    assert calls.judged == [["Fabric tips", "Xbox news OUT", "Copilot Studio in 60 seconds", "Power Apps short"]]
    assert "YouTube description: Full description of IN000000001." in calls.judged_input[0]
    assert calls.model_calls == 1
    # Every decision is written down, one database write per step, so the next run skips these videos. The 3rd
    # in-scope video was not needed: it gets no record and the next run can keep it. The oldest was not looked at.
    assert calls.writes == 2
    assert calls.records == [("GPU00000000", "out_of_scope", 7), ("LONG0000000", "too_long", 7),
                             ("IN000000001", "saved", 7), ("OUT00000000", "out_of_scope", 7),
                             ("IN000000002", "saved", 7)]
    assert result.new_count == 7 and result.checked_count == 6 and len(result.videos) == 2


def test_a_customer_story_about_a_product_in_scope_is_left_out_and_written_down():
    feed = [video("STORY000001", "How Contoso runs on Fabric STORY", hours=1),
            video("IN000000001", "Fabric tips", hours=2)]
    result, calls = _run(count=2, feed=feed)
    assert calls.saved == [("IN000000001", 60)] and calls.model_calls == 1  # still the judge's one call
    assert [(x["title"], x["reason"]) for x in result.left_out] == [
        ("How Contoso runs on Fabric STORY", "Customer story: A customer runs Fabric.")]
    assert ("STORY000001", "out_of_scope", 7) in calls.records  # so no later run checks it again


def test_videos_checked_before_are_skipped_and_nothing_new_says_so():
    result, calls = _run(feed=[video("SEEN0000001"), video("SEEN0000002")], checked={"SEEN0000001", "SEEN0000002"})
    assert result.status == "no_new" and calls.lengths == [] and calls.judged == []
    assert result.message == ("No new videos. All 2 videos your YouTube sources uploaded in the last 20 days were "
                              "checked before.")


def test_only_uploads_from_the_last_20_days_are_looked_at():
    feed = [video("NEW00000001", "Fabric tips", hours=19 * 24), video("OLD00000001", "Fabric news", hours=20 * 24 + 1),
            dataclasses.replace(video("NODATE00001", "Fabric undated"), published_at=None)]
    result, calls = _run(count=3, feed=feed)
    # The old and the undated video are skipped before any check: no length call, no judge, nothing written down.
    assert calls.lengths == ["NEW00000001"] and calls.judged == [["Fabric tips"]]
    assert [r[0] for r in calls.records] == ["NEW00000001"] and result.new_count == 1


def test_no_upload_in_the_last_20_days_says_so():
    result, calls = _run(feed=[video("OLD00000001", hours=21 * 24)])
    assert result.status == "no_new" and calls.lengths == [] and calls.judged == [] and calls.records == []
    assert result.message == "No new videos. None of your YouTube sources uploaded a regular video in the last 20 days."


def test_nothing_short_and_in_scope_says_so():
    result, calls = _run(count=1, feed=[video("LONG0000001"), video("LONG0000002", hours=2)],
                         durations={"LONG0000001": 181, "LONG0000002": 900})
    assert result.status == "no_match" and calls.saved == [] and calls.judged == []
    assert result.message == ("Checked 2 new videos; none was 3 minutes or shorter and a Microsoft product video "
                              "inside Dynatech's scope.")


def test_a_length_that_cannot_be_read_is_not_written_down_so_the_next_run_tries_again():
    result, calls = _run(count=1, feed=[video("IN000000001", "Fabric tips")], details_error=FetchError("HTTP 503"))
    assert calls.records == [] and result.status == "no_match" and calls.judged == []
    assert result.warnings == ["Couldn't read the length of 1 video this time (HTTP 503); the next run tries again."]


def test_a_removed_or_upcoming_video_is_not_decided_yet():
    feed = [video("GONE0000000", "Fabric tips"), video("SOON0000000", "Fabric live", hours=2)]
    result, calls = _run(count=1, feed=feed, durations={"GONE0000000": "missing", "SOON0000000": None})
    assert calls.records == [] and calls.judged == []
    assert result.warnings == ["YouTube gave no details for 'Fabric tips' (private or removed?); the next run tries "
                               "again."]  # an upcoming video just waits, without a warning


def test_without_a_youtube_key_the_run_stops_and_says_how_to_fix_it():
    result, calls = _run(feed=[video("IN000000001")], key=None)
    assert result.status == "failed" and result.message == youtube.MISSING_KEY_MESSAGE
    assert "Add YOUTUBE_API_KEY to backend/.env" in result.message
    assert calls.read == [] and result.youtube_api_calls == 0


def test_a_refused_key_or_used_up_quota_stops_the_run_with_the_reason():
    quota = YouTubeAccessError("The YouTube Data API's daily quota for this key is used up.")
    result, calls = _run(feed=[video("IN000000001")], channel_error=quota)
    assert result.status == "failed" and result.message == str(quota) and calls.judged == []
    # Mid-run: the title decisions of the batch are still written, nothing else is decided.
    feed = [video("GPU00000000", "New GPU nodes", hours=1), video("IN000000001", "Fabric tips", hours=2)]
    result, calls = _run(count=1, feed=feed, details_error=quota)
    assert result.status == "failed" and result.message == str(quota)
    assert calls.records == [("GPU00000000", "out_of_scope", 7)] and calls.judged == []
    assert result.warnings == [f"{quota} The next run checks these videos again."]


def test_when_the_judge_is_down_nothing_is_saved_or_written_down():
    result, calls = _run(count=1, feed=[video("IN000000001", "Fabric tips")], judge_down=True)
    assert calls.saved == [] and calls.records == [] and result.status == "no_match"
    assert result.warnings[0].startswith("The scope judge couldn't be reached")


def test_when_the_database_write_fails_nothing_counts_as_kept_and_the_run_says_so():
    result, calls = _run(count=1, feed=[video("IN000000001", "Fabric tips")], write_fails=True)
    assert result.videos == [] and result.status == "no_match"
    assert result.warnings == ["Couldn't save this batch's kept videos and decisions (RuntimeError); "
                               "the next run checks these videos again."]


def test_a_run_stops_after_its_budget_of_videos_to_look_at():
    feed = [video(f"LONG{i:07d}", hours=i + 1) for i in range(60)]
    result, calls = _run(count=1, feed=feed, durations={v.video_id: 600 for v in feed})
    assert result.checked_count == agent.MAX_CHECKS_PER_RUN and len(calls.lengths) == agent.MAX_CHECKS_PER_RUN


def test_no_youtube_source_and_unreadable_channels_fail_with_a_plain_reason():
    result, _ = _run(sources=[FABRIC_BLOG])
    assert result.status == "failed" and "No YouTube sources set up for industry 'IT'" in result.message
    result, _ = _run(feed=[])
    assert result.status == "failed" and result.message == "None of the YouTube sources could be read this time."


def test_a_second_run_at_the_same_time_is_refused():
    result, calls = _run(lock=False, feed=[video("IN000000001")])
    assert result.status == "in_progress" and calls.read == [] and calls.saved == []


def test_one_broken_channel_does_not_stop_the_others():
    second = Source("video", "Microsoft Fabric", "https://www.youtube.com/@MicrosoftFabric", "IT", True, 4)
    third = Source("video", "Old link", "https://www.youtube.com/c/OldName", "IT", True, 5)

    class Client:
        def channel_videos(self, source):
            if source is second:
                raise ValueError("bad answer")
            if source is third:
                raise FetchError("the link doesn't name a channel the YouTube Data API can look up")
            return [video("IN000000001")]

    found, skipped = agent._read_channels(Client(), [AZURE_CHANNEL, second, third])
    assert [v.video_id for v in found] == ["IN000000001"]
    assert skipped == [
        {"url": second.url, "category": "Microsoft Fabric", "reason": "could not read the channel (ValueError)"},
        {"url": third.url, "category": "Old link",
         "reason": "the link doesn't name a channel the YouTube Data API can look up"},
    ]


@pytest.mark.parametrize("count, expected", [(0, 1), (3, 3), (50, agent.MAX_VIDEOS_PER_RUN)])
def test_the_number_of_videos_is_kept_between_1_and_the_maximum(count, expected):
    result, _ = _run(count=count, feed=[])
    assert result.requested == expected


def test_every_run_writes_its_own_process_log(_log_dir):
    result, _ = _run(count=2, feed=FEED_VIDEOS, durations={"LONG0000000": 600, "IN000000002": 175})
    logs = list(_log_dir.glob("video_agent_*_IT.log"))
    assert len(logs) == 1 and result.log_file.endswith(logs[0].name)
    text = logs[0].read_text(encoding="utf-8")
    for expected in [
        "=== Video Agent run: industry IT, keep up to 2 videos",
        "STEP 1  Read 1 YouTube source through the YouTube Data API (blog and eBook sources are not read)",
        "read  source 'Azure (our name)' = YouTube channel 'Microsoft Azure': 7 uploads",
        "7 are new",
        "BATCH 1",
        "OUT   New GPU nodes for AI: 'GPU' is an excluded word",
        "STEP 3  Length, from the YouTube Data API (videos.list",
        "OUT   Power BI deep dive: 10:00, too long",
        "Written to the database in one go: 0 kept videos, 2 decisions",
        "'Fabric tips': subtitles found (en, 13 characters",
        "no summary step",
        "Judge instructions (the same for every judge call; shown once)",
        "Dynatech does not sell Office or Microsoft 365 services",
        "[id: 0]\n      title: Fabric tips\n      subtitles: Spoken words.\n"
        "      YouTube description: Full description of IN000000001.",
        "Its raw answer (the submit_verdicts call)",
        "of one of these kinds: product update, product or service (Microsoft's own "
        "product videos, never customer stories)",
        "  - customer story: a customer's, partner's or other organisation's story",
        "#0 IN SCOPE   Fabric tips | pillar: Data & BI | products: Fabric | kind: product update | About Fabric.",
        "#1 OUT        Xbox news OUT | kind: product update | Not a Dynatech product.",
        "KEEP       Fabric tips (1:00, Microsoft Azure)",
        "NOT NEEDED Power Apps short",
        "Written to the database in one go: 2 kept videos, 3 decisions",
        "Stopped looking: the number asked for is kept.",
        "=== Result: ok. Saved 2 videos, left out 3.",
        "YouTube Data API: 3 calls this run = 3 quota units of the 10,000 a day.",
    ]:
        assert expected in text, expected
    # The next runs each write their own file, even within the same second, and say why they stopped.
    second, _ = _run(count=1, feed=[video("IN000000009", "Fabric tips")])
    third, _ = _run(count=1, feed=[video("IN000000009", "Fabric tips")], key=None)
    names = {result.log_file, second.log_file, third.log_file}
    assert len(names) == 3 and len(list(_log_dir.glob("video_agent_*.log"))) == 3
    third_text = (_log_dir.parent / third.log_file).read_text(encoding="utf-8")  # relative to the project folder
    assert "Stopped: The YouTube Data API key is missing." in third_text
    assert "YouTube Data API: 0 calls this run" in third_text


def test_a_log_file_that_cannot_be_created_does_not_stop_the_run(_log_dir):
    def broken(path):
        raise OSError("disk full")

    with patch.object(agent.trace, "to_file", broken):
        result, _ = _run(count=1, feed=[video("IN000000001", "Fabric tips")])
    assert result.log_file is None and result.status == "ok" and list(_log_dir.iterdir()) == []


@pytest.mark.parametrize("seconds, shown", [(0, "0:00"), (59, "0:59"), (180, "3:00"), (641, "10:41")])
def test_durations_are_shown_as_minutes_and_seconds(seconds, shown):
    assert agent.format_duration(seconds) == shown
