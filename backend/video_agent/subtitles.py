"""Reads a YouTube video's subtitles (as one text) via youtube-transcript-api, for the Video Agent's scope judge.

This is the one place in the project where a third-party library is used instead of plain `requests`: YouTube's
timedtext endpoint requires a proof-of-origin token from a real browser session (confirmed empirically - a direct
request returns 200 OK with an empty body), which this actively-maintained library replicates and keeps up to date
as YouTube changes its anti-bot measures.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import requests
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    AgeRestricted,
    NoTranscriptFound,
    RequestBlocked,
    TranscriptsDisabled,
    VideoUnavailable,
    VideoUnplayable,
)

from research_agent.fetchers._http import FetchError

# The library's own HTTP calls have no timeout by default, which has made this step hang (observed live). A session
# with a default timeout turns a hang into an ordinary FetchError.
_DEFAULT_TIMEOUT_SECONDS = 20


class _TimeoutSession(requests.Session):
    def request(self, *args, **kwargs):
        kwargs.setdefault("timeout", _DEFAULT_TIMEOUT_SECONDS)
        return super().request(*args, **kwargs)


_VIDEO_ID_PATTERNS = [
    re.compile(r"[?&]v=([0-9A-Za-z_-]{11})"),
    re.compile(r"youtu\.be/([0-9A-Za-z_-]{11})"),
    re.compile(r"/shorts/([0-9A-Za-z_-]{11})"),
]

# A durable fact about the video (no captions, or it can't be watched): "no subtitles". Anything else (blocked,
# rate-limited, network error) is a problem with this attempt and is raised as FetchError.
_NO_SUBTITLES: tuple[type[Exception], ...] = (
    TranscriptsDisabled,
    NoTranscriptFound,
    VideoUnavailable,
    VideoUnplayable,
    AgeRestricted,
)


class SubtitlesBlocked(FetchError):
    """YouTube refuses subtitle requests from this computer for now: it does so for a while after many of them. Every
    further request can make that last longer, so a run stops asking (video_agent/transcripts.py SubtitleGate)."""


@dataclass
class Subtitles:
    available: bool
    text: str = ""  # every subtitle line joined into one text
    language: str | None = None


def extract_video_id(video_url: str) -> str:
    for pattern in _VIDEO_ID_PATTERNS:
        match = pattern.search(video_url)
        if match:
            return match.group(1)
    raise FetchError(f"could not extract a video id from {video_url!r}")


def fetch_subtitles(video_url: str) -> Subtitles:
    """The video's subtitles, or available=False when YouTube has none for it. Raises FetchError when they could not
    be read this time."""
    video_id = extract_video_id(video_url)
    try:
        fetched = YouTubeTranscriptApi(http_client=_TimeoutSession()).fetch(video_id)
    except _NO_SUBTITLES:
        return Subtitles(available=False)
    except RequestBlocked as exc:  # IpBlocked is a kind of RequestBlocked
        raise SubtitlesBlocked(
            "YouTube is blocking subtitle requests from this computer for now (too many requests)"
        ) from exc
    except Exception as exc:
        # The library's messages run to many lines of advice; the first line says what happened.
        first_line = next((line.strip() for line in str(exc).splitlines() if line.strip()), type(exc).__name__)
        raise FetchError(f"subtitles could not be read: {first_line}") from exc

    text = " ".join(s["text"].strip() for s in fetched.to_raw_data() if (s.get("text") or "").strip())
    return Subtitles(available=bool(text), text=text, language=getattr(fetched, "language_code", None))
