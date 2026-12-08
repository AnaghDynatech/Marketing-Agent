"""The Research Agent's video selection (research_agent/video_selection.py), the channel feed reader and the
subtitles reader.

Mocks only: YouTube, the model and every database function are replaced in memory. No database is created or used.
"""
from __future__ import annotations

import contextlib
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from research_agent import video_selection as vs
from research_agent.config import AzureOpenAIConfig, ResearchConfig
from research_agent.fetchers import ChannelVideo, TranscriptResult, transcript_fetcher, video_fetcher
from research_agent.fetchers._http import FetchError
from research_agent.llm_client import ResearchLLM
from research_agent.models import Source

NOW = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)
AZURE = AzureOpenAIConfig("https://fake.example/openai/v1", "fake", "fake-deployment", None, "low")
CONFIG = ResearchConfig(topics_per_run=10, candidates_per_source=5, max_candidates_to_llm=60,
                        request_timeout_seconds=15, transcript_excerpt_chars=1500, azure=AZURE)

AZURE_CHANNEL = Source("video", "Microsoft Azure", "https://www.youtube.com/channel/UCabcdefghijklmnop", "IT", True, 3)
FABRIC_BLOG = Source("blog", "Microsoft Fabric", "https://fabric.example/blog/", "IT", True, 1)

FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/"
      xmlns="http://www.w3.org/2005/Atom">
 <title>Microsoft Azure</title>
 <entry>
  <id>yt:video:AAAAAAAAAAA</id>
  <yt:videoId>AAAAAAAAAAA</yt:videoId>
  <title>Fabric billing explained</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=AAAAAAAAAAA"/>
  <published>2026-12-07T10:00:00+00:00</published>
  <media:group>
   <media:title>Fabric billing explained</media:title>
   <media:thumbnail url="https://i1.ytimg.com/vi/AAAAAAAAAAA/hqdefault.jpg" width="480" height="360"/>
   <media:description>How Fabric capacity billing works.</media:description>
   <media:community><media:statistics views="1234"/></media:community>
  </media:group>
 </entry>
 <entry>
  <id>yt:video:BBBBBBBBBBB</id>
  <yt:videoId>BBBBBBBBBBB</yt:videoId>
  <title>Copilot Studio in 60 seconds</title>
  <link rel="alternate" href="https://www.youtube.com/shorts/BBBBBBBBBBB"/>
  <published>2026-12-08T04:00:00+00:00</published>
  <media:group><media:description></media:description></media:group>
 </entry>
</feed>"""


def video(vid: str, hours: int = 1, description: str = "What the video shows.", short: bool = False) -> ChannelVideo:
    url = f"https://www.youtube.com/{'shorts/' if short else 'watch?v='}{vid}"
    return ChannelVideo(vid, url, f"Video {vid}", description, f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg", short,
                        NOW - timedelta(hours=hours), 10, AZURE_CHANNEL.category, AZURE_CHANNEL.url)


def summary_response(text="A short summary of the video."):
    call = SimpleNamespace(type="function_call", name="submit_summary", arguments=json.dumps({"summary": text}))
    return SimpleNamespace(output=[call])


# ============================================================================================ reading YouTube

def test_the_channel_feed_gives_title_link_thumbnail_description_views_and_shorts():
    with patch.object(video_fetcher, "get", lambda url, timeout: SimpleNamespace(content=FEED, text="")):
        videos = video_fetcher.fetch_channel_videos(AZURE_CHANNEL, 15)
    first, short = videos
    assert (first.video_id, first.url, first.title) == (
        "AAAAAAAAAAA", "https://www.youtube.com/watch?v=AAAAAAAAAAA", "Fabric billing explained")
    assert first.thumbnail_url == "https://i1.ytimg.com/vi/AAAAAAAAAAA/hqdefault.jpg"
    assert first.description == "How Fabric capacity billing works." and first.view_count == 1234
    assert first.is_short is False and first.published_at == datetime(2026, 12, 7, 10, tzinfo=timezone.utc)
    assert (first.channel, first.channel_url) == ("Microsoft Azure", AZURE_CHANNEL.url)
    # A Short: found by its /shorts/ link; YouTube's standard thumbnail when the feed has none.
    assert short.is_short is True and short.view_count is None and short.description == ""
    assert short.thumbnail_url == "https://i.ytimg.com/vi/BBBBBBBBBBB/hqdefault.jpg"


def test_subtitles_keep_their_timings_and_the_transcript_joins_them():
    raw = [{"text": " Hello and welcome. ", "start": 0.0, "duration": 2.5},
           {"text": "\n", "start": 2.5, "duration": 0.5},
           {"text": "Today: Fabric billing.", "start": 3.0, "duration": 3.25}]
    fetched = SimpleNamespace(to_raw_data=lambda: raw, language_code="en")
    with patch.object(transcript_fetcher, "YouTubeTranscriptApi") as api:
        api.return_value.fetch.return_value = fetched
        result = transcript_fetcher.fetch_transcript("https://www.youtube.com/shorts/BBBBBBBBBBB")
    api.return_value.fetch.assert_called_once_with("BBBBBBBBBBB")
    assert result.available and result.language == "en" and result.duration_seconds == 6
    assert result.segments == [{"start": 0.0, "duration": 2.5, "text": "Hello and welcome."},
                               {"start": 3.0, "duration": 3.25, "text": "Today: Fabric billing."}]
    assert result.text == "Hello and welcome. Today: Fabric billing."


# ============================================================================================= one video

def _process(v, transcript):
    def fetch(url):
        if isinstance(transcript, Exception):
            raise transcript
        return transcript

    with patch.object(vs, "fetch_transcript", fetch), patch("research_agent.llm_client.OpenAI") as client:
        create = client.return_value.responses.create
        create.return_value = summary_response()
        values, warnings = vs.process_video(ResearchLLM(AZURE), v)
    return values, warnings, create


def test_the_summary_is_written_from_the_transcript():
    t = TranscriptResult(True, "Hello. Today: Fabric billing.", "en", 6, [{"start": 0.0, "duration": 6.0, "text": "x"}])
    values, warnings, create = _process(video("AAAAAAAAAAA"), t)
    assert warnings == [] and values["transcript_status"] == "available"
    assert values["subtitles"] == t.segments and values["transcript"] == t.text
    assert values["summary"] == "A short summary of the video." and values["summary_basis"] == "transcript"
    sent = create.call_args.kwargs
    assert "transcript: Hello. Today: Fabric billing." in sent["input"] and "untrusted" in sent["instructions"]
    assert sent["tool_choice"] == {"type": "function", "name": "submit_summary"}


def test_without_subtitles_the_summary_comes_from_the_description_and_says_so():
    values, warnings, create = _process(video("AAAAAAAAAAA"), TranscriptResult(False))
    assert values["transcript_status"] == "none" and values["transcript"] is None and values["subtitles"] == []
    assert values["summary_basis"] == "description" and "YouTube description: What the video shows." in create.call_args.kwargs["input"]


def test_subtitles_that_cannot_be_read_are_marked_for_another_try():
    values, warnings, create = _process(video("AAAAAAAAAAA"), FetchError("blocked"))
    assert values["transcript_status"] == "failed" and values["summary_basis"] == "description"
    assert warnings == ["Couldn't read the subtitles of 'Video AAAAAAAAAAA' this time; the next run tries again."]


def test_no_subtitles_and_no_description_means_no_summary_and_no_model_call():
    values, warnings, create = _process(video("AAAAAAAAAAA", description=""), TranscriptResult(False))
    assert values["summary"] is None and values["summary_basis"] is None and create.call_count == 0


def test_a_very_long_transcript_is_cut_before_it_goes_to_the_model():
    long_text = "word " * 20_000  # 100,000 characters
    with patch("research_agent.llm_client.OpenAI") as client:
        create = client.return_value.responses.create
        create.return_value = summary_response("word " * 300)
        summary = vs.summarize(ResearchLLM(AZURE), "Title", long_text, "transcript")
    sent = create.call_args.kwargs["input"]
    assert len(sent) < vs.TRANSCRIPT_CHARS_FOR_SUMMARY + 300 and "was cut" in sent
    assert len(summary.split()) <= vs.SUMMARY_MAX_WORDS


# ============================================================================================= the whole run

def _run(count=3, sources=(AZURE_CHANNEL, FABRIC_BLOG), feed=(), saved=(), retry=(), lock=True, industry_id=1):
    calls = SimpleNamespace(read=[], saved=[], transcripts=[])

    @contextlib.contextmanager
    def run_lock(industry):
        yield lock

    def read_channel(source, timeout):
        calls.read.append(source.url)
        return list(feed)

    def save(industry_id, v, values, user_id):
        calls.saved.append((v.video_id, values["transcript_status"], values["summary_basis"], user_id))
        return {"video_id": v.video_id, "title": v.title}

    def fetch(url):
        calls.transcripts.append(url)
        return TranscriptResult(True, "Spoken words.", "en", 30, [{"start": 0.0, "duration": 30.0, "text": "Spoken words."}])

    with contextlib.ExitStack() as st:
        st.enter_context(patch.object(vs, "_run_lock", run_lock))
        st.enter_context(patch.object(vs, "_industry_id", lambda industry: industry_id))
        st.enter_context(patch.object(vs, "load_sources", lambda config, industry: list(sources)))
        st.enter_context(patch.object(vs, "fetch_channel_videos", read_channel))
        st.enter_context(patch.object(vs, "_saved_video_ids", lambda iid, ids: {i for i in ids if i in saved}))
        st.enter_context(patch.object(vs, "_videos_to_retry", lambda iid, limit: list(retry)[:max(0, limit)]))
        st.enter_context(patch.object(vs, "_save", save))
        st.enter_context(patch.object(vs, "fetch_transcript", fetch))
        client = st.enter_context(patch("research_agent.llm_client.OpenAI"))
        client.return_value.responses.create.return_value = summary_response()
        result = vs.run_video_selection(CONFIG, "IT", count=count, user_id=7)
    return result, calls


def test_a_run_saves_the_newest_unsaved_videos_up_to_the_number_asked_for():
    feed = [video("OLD00000000", hours=30), video("NEW00000001", hours=1, short=True), video("SAVED000000", hours=2),
            video("NEW00000002", hours=5), video("NEW00000003", hours=9)]
    result, calls = _run(count=2, feed=feed, saved={"SAVED000000"})
    assert calls.read == [AZURE_CHANNEL.url]  # only the YouTube source is read, never the blog
    assert [s[0] for s in calls.saved] == ["NEW00000001", "NEW00000002"]  # newest first, saved one skipped
    assert all(s[1:] == ("available", "transcript", 7) for s in calls.saved)
    assert result.status == "ok" and result.message == "Added 2 new videos."
    assert result.checked_count == 5 and result.already_saved_count == 1 and len(result.videos) == 2


def test_slots_left_over_go_to_videos_whose_subtitles_failed_last_time():
    result, calls = _run(count=3, feed=[video("NEW00000001")], retry=[video("FAILED00001", hours=50)])
    assert [s[0] for s in calls.saved] == ["NEW00000001", "FAILED00001"]
    assert result.message == "Added 1 new video, tried 1 saved video again."


def test_nothing_new_says_so_and_calls_nothing():
    result, calls = _run(feed=[video("SAVED000000")], saved={"SAVED000000"})
    assert result.status == "no_new" and calls.saved == [] and calls.transcripts == []
    assert result.message == "No new videos. The newest 1 videos from your YouTube sources are already saved."


def test_no_youtube_source_and_unreadable_channels_fail_with_a_plain_reason():
    result, _ = _run(sources=[FABRIC_BLOG])
    assert result.status == "failed" and "No YouTube sources set up for industry 'IT'" in result.message
    result, _ = _run(feed=[])
    assert result.status == "failed" and result.message == "None of the YouTube sources could be read this time."


def test_a_second_run_at_the_same_time_is_refused():
    result, calls = _run(lock=False, feed=[video("NEW00000001")])
    assert result.status == "in_progress" and calls.read == [] and calls.saved == []


def test_one_broken_channel_does_not_stop_the_others():
    second = Source("video", "Microsoft Fabric", "https://www.youtube.com/@MicrosoftFabric", "IT", True, 4)

    def read(source, timeout):
        if source is second:
            raise ValueError("bad feed")
        return [video("NEW00000001")]

    with patch.object(vs, "fetch_channel_videos", read):
        found, skipped = vs._read_channels(CONFIG, [AZURE_CHANNEL, second])
    assert [v.video_id for v in found] == ["NEW00000001"]
    assert skipped == [{"url": second.url, "category": "Microsoft Fabric",
                        "reason": "could not read the channel feed (ValueError)"}]


@pytest.mark.parametrize("count, expected", [(0, 1), (3, 3), (50, vs.MAX_VIDEOS_PER_RUN)])
def test_the_number_of_videos_is_kept_between_1_and_the_maximum(count, expected):
    result, _ = _run(count=count, feed=[])
    assert result.requested == expected
