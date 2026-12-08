"""Fetches a YouTube video's subtitle/transcript track via youtube-transcript-api.

This is the one place in the project where a third-party library is used
instead of plain `requests`: YouTube's timedtext endpoint now requires a
proof-of-origin token from a real browser session (confirmed empirically - a
direct request to it returns 200 OK with an empty body), which this
actively-maintained library replicates and keeps up to date as YouTube
changes its anti-bot measures. Reimplementing that ourselves would mean
privately re-fighting YouTube indefinitely instead of relying on a
widely-used library that already does.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import requests
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    AgeRestricted,
    NoTranscriptFound,
    TranscriptsDisabled,
    VideoUnavailable,
    VideoUnplayable,
)

from ._http import FetchError

# The library's own HTTP calls to YouTube have no timeout by default, which
# has caused this step to hang indefinitely (observed live, more than once)
# instead of failing fast like every other fetch in this project. A session
# that injects a default timeout turns a hang into an ordinary FetchError.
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

# These describe a durable fact about the video itself (no captions exist, or
# the video can't be watched at all) - safe to cache permanently as
# has_transcript=False. Anything else (blocked, rate-limited, unparsable
# response, network error, etc.) is a problem with *this attempt*, not a fact
# about the video, and must not be cached as "no transcript" - it's raised as
# a FetchError instead so the caller just retries on a later run.
_PERMANENT_NO_TRANSCRIPT: tuple[type[Exception], ...] = (
    TranscriptsDisabled,
    NoTranscriptFound,
    VideoUnavailable,
    VideoUnplayable,
    AgeRestricted,
)


@dataclass
class TranscriptResult:
    available: bool
    text: str = ""  # the transcript: every subtitle line joined into one text
    language: str | None = None
    duration_seconds: int | None = None
    # The subtitles: each line with its start time and length in seconds, as YouTube gives them.
    segments: list[dict] = field(default_factory=list)


def extract_video_id(video_url: str) -> str:
    for pattern in _VIDEO_ID_PATTERNS:
        match = pattern.search(video_url)
        if match:
            return match.group(1)
    raise FetchError(f"could not extract a video id from {video_url!r}")


def fetch_transcript(video_url: str) -> TranscriptResult:
    """Returns a result once the video's transcript status is known for
    certain (has one, or confirmed doesn't). Raises FetchError for anything
    environmental - the caller must not cache that as a permanent fact."""
    video_id = extract_video_id(video_url)

    try:
        fetched = YouTubeTranscriptApi(http_client=_TimeoutSession()).fetch(video_id)
    except _PERMANENT_NO_TRANSCRIPT:
        return TranscriptResult(available=False)
    except FetchError:
        raise
    except Exception as exc:
        raise FetchError(f"transcript fetch failed: {exc}") from exc

    raw = fetched.to_raw_data()
    segments = [
        {"start": round(float(s.get("start", 0)), 2), "duration": round(float(s.get("duration", 0)), 2),
         "text": s["text"].strip()}
        for s in raw
        if (s.get("text") or "").strip()
    ]
    text = " ".join(s["text"] for s in segments)

    duration_seconds = None
    if raw:
        last = raw[-1]
        duration_seconds = round(last.get("start", 0) + last.get("duration", 0))

    return TranscriptResult(
        available=True,
        text=text,
        language=getattr(fetched, "language_code", None),
        duration_seconds=duration_seconds,
        segments=segments,
    )
