"""Reading a YouTube video's English subtitles with yt-dlp (video_agent/subtitles.py): which track is read, how it
becomes one text, and how YouTube refusing or failing is reported.

No network and no YouTube: yt_dlp.YoutubeDL is replaced by a fake that answers with a given video's subtitle tracks
and writes the chosen subtitle file the way yt-dlp does.
"""
from __future__ import annotations

import json
import os
import socket
from types import SimpleNamespace

import pytest
import yt_dlp

from research_agent.fetchers._http import FetchError
from video_agent import subtitles
from video_agent.subtitles import Subtitles, SubtitlesBlocked

URL = "https://www.youtube.com/watch?v=AAAAAAAAAAA"
JSON3 = json.dumps({"events": [
    {"tStartMs": 0, "segs": [{"utf8": "Hello and "}, {"utf8": "welcome."}]},
    {"tStartMs": 2500, "aAppend": 1, "segs": [{"utf8": "\n"}]},
    {"tStartMs": 3000},  # an event without words
    {"tStartMs": 3100, "segs": [{"utf8": "  Today:   Fabric billing. "}]},
]})
TRACK = [{"ext": "json3", "url": "https://www.youtube.com/api/timedtext?fmt=json3"}]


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


def fake_ytdlp(monkeypatch, info=None, written="subtitles.en.json3", content=JSON3, extract_error=None,
               download_error=None):
    """Replaces yt_dlp.YoutubeDL. `seen` records the options, the track asked for and the temporary folder."""
    seen = SimpleNamespace(options=None, asked=None, folder=None, downloads=0, closed=False)

    class FakeYoutubeDL:
        def __init__(self, params):
            self.params = dict(params)
            seen.options = dict(params)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            seen.closed = True
            return False

        def extract_info(self, url, download):
            assert download is False and url == URL
            if extract_error:
                raise extract_error
            return info

        def process_ie_result(self, result, download):
            assert download is True and result is info
            seen.downloads += 1
            seen.asked = (self.params["writesubtitles"], self.params["writeautomaticsub"],
                          self.params["subtitleslangs"])
            if download_error:
                raise download_error
            folder = self.params["outtmpl"].rsplit("subtitles.%(ext)s", 1)[0]
            seen.folder = folder
            if written:
                with open(folder + written, "w", encoding="utf-8") as fh:
                    fh.write(content)

    monkeypatch.setattr(subtitles.yt_dlp, "YoutubeDL", FakeYoutubeDL)
    return seen


def test_the_uploaders_english_subtitles_win_over_youtubes_automatic_captions(monkeypatch):
    seen = fake_ytdlp(monkeypatch, {"subtitles": {"de": TRACK, "en": TRACK},
                                    "automatic_captions": {"en": TRACK, "fr": TRACK}})
    result = subtitles.fetch_subtitles(URL)
    assert result == Subtitles(True, "Hello and welcome. Today: Fabric billing.", "en")
    assert seen.asked == (True, False, ["en"])  # only that one track: one request to YouTube's caption service
    assert seen.downloads == 1


def test_english_subtitles_with_a_region_are_the_uploaders_too(monkeypatch):
    seen = fake_ytdlp(monkeypatch, {"subtitles": {"en-GB": TRACK, "en-US": TRACK, "en-de": TRACK},
                                    "automatic_captions": {"en": TRACK}}, written="subtitles.en-GB.json3")
    assert subtitles.fetch_subtitles(URL).language == "en-GB"
    assert seen.asked == (True, False, [r"en\-GB"])  # yt-dlp reads the languages as patterns


def test_youtubes_automatic_english_captions_are_used_when_the_uploader_gave_none(monkeypatch):
    seen = fake_ytdlp(monkeypatch, {"subtitles": {"de": TRACK}, "automatic_captions": {"fr": TRACK, "en": TRACK}})
    assert subtitles.fetch_subtitles(URL).text == "Hello and welcome. Today: Fabric billing."
    assert seen.asked == (False, True, ["en"])


@pytest.mark.parametrize("info", [{}, {"subtitles": None, "automatic_captions": None},
                                  {"subtitles": {"de": TRACK}, "automatic_captions": {"de": TRACK, "en-de": TRACK}}])
def test_no_english_subtitles_is_a_fact_and_nothing_is_downloaded(monkeypatch, info):
    seen = fake_ytdlp(monkeypatch, info)
    assert subtitles.fetch_subtitles(URL) == Subtitles(False)
    assert seen.downloads == 0


def test_only_the_subtitles_are_read_never_the_video_and_yt_dlp_prints_nothing(monkeypatch):
    seen = fake_ytdlp(monkeypatch, {"subtitles": {"en": TRACK}})
    subtitles.fetch_subtitles(URL)
    options = seen.options
    assert options["skip_download"] is True and options["subtitlesformat"] == "json3"
    assert options["quiet"] is True and options["no_warnings"] is True
    assert isinstance(options["logger"], subtitles._QuietLog)  # its messages go to the log, not the console
    assert options["socket_timeout"] == subtitles.TIMEOUT_SECONDS


def test_the_temporary_folder_is_deleted_afterwards(monkeypatch):
    seen = fake_ytdlp(monkeypatch, {"subtitles": {"en": TRACK}})
    subtitles.fetch_subtitles(URL)
    assert seen.folder and not os.path.exists(seen.folder)


@pytest.mark.parametrize("message", [
    "ERROR: Unable to download video subtitles for 'en': HTTP Error 429: Too Many Requests",
    "ERROR: [youtube] AAAAAAAAAAA: Sign in to confirm you're not a bot. Use --cookies-from-browser",
])
def test_youtube_refusing_is_subtitles_blocked(monkeypatch, message):
    fake_ytdlp(monkeypatch, {"subtitles": {"en": TRACK}}, download_error=yt_dlp.utils.DownloadError(message))
    with pytest.raises(SubtitlesBlocked, match="YouTube"):
        subtitles.fetch_subtitles(URL)


def test_other_problems_are_a_plain_fetch_error(monkeypatch):
    fake_ytdlp(monkeypatch, extract_error=yt_dlp.utils.DownloadError(
        "ERROR: [youtube] AAAAAAAAAAA: Video unavailable. This video is private\nMore advice from yt-dlp"))
    with pytest.raises(FetchError, match=r"^subtitles could not be read: Video unavailable\. This video is private$"):
        subtitles.fetch_subtitles(URL)

    fake_ytdlp(monkeypatch, {"subtitles": {"en": TRACK}}, download_error=RuntimeError("a yt-dlp bug"))
    with pytest.raises(FetchError, match=r"\(RuntimeError\)"):
        subtitles.fetch_subtitles(URL)

    fake_ytdlp(monkeypatch, {"subtitles": {"en": TRACK}}, written=None)
    with pytest.raises(FetchError, match="wrote no subtitle file"):
        subtitles.fetch_subtitles(URL)


def test_an_empty_subtitle_track_counts_as_no_subtitles(monkeypatch):
    fake_ytdlp(monkeypatch, {"subtitles": {"en": TRACK}}, content=json.dumps({"events": [{"segs": [{"utf8": " "}]}]}))
    assert subtitles.fetch_subtitles(URL).available is False


def test_a_link_without_a_video_is_an_error_before_yt_dlp_is_asked(monkeypatch):
    seen = fake_ytdlp(monkeypatch, {"subtitles": {"en": TRACK}})
    with pytest.raises(FetchError, match="could not extract a video id"):
        subtitles.fetch_subtitles("https://www.youtube.com/@MicrosoftAzure")
    assert seen.options is None


def test_webvtt_and_srt_are_read_without_timings_tags_or_repeated_lines():
    vtt = ("WEBVTT\nKind: captions\nLanguage: en\n\n00:00:00.000 --> 00:00:02.000\n<c>Hello</c> and welcome.\n\n"
           "00:00:02.000 --> 00:00:04.000\nHello and welcome.\nToday: Fabric.\n")
    assert subtitles.subtitle_text(vtt, "vtt") == "Hello and welcome. Today: Fabric."
    srt = "1\n00:00:00,000 --> 00:00:02,000\nHello.\n\n2\n00:00:02,000 --> 00:00:04,000\nBye.\n"
    assert subtitles.subtitle_text(srt, "srt") == "Hello. Bye."


@pytest.mark.parametrize("url, video_id", [
    ("https://www.youtube.com/watch?v=AAAAAAAAAAA&t=10", "AAAAAAAAAAA"),
    ("https://youtu.be/BBBBBBBBBBB", "BBBBBBBBBBB"),
    ("https://www.youtube.com/shorts/CCCCCCCCCCC", "CCCCCCCCCCC"),
])
def test_the_video_id_is_read_from_any_youtube_link(url, video_id):
    assert subtitles.extract_video_id(url) == video_id
