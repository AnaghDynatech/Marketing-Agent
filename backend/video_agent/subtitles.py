"""Reads a YouTube video's English subtitles, as one text, with yt-dlp: what is said in the video, for its AI caption
(video_agent/transcripts.py keeps it; it is read when a video is saved).

The uploader's English subtitles are used when the video has some, else YouTube's automatic English captions. They
come from YouTube's caption service, which refuses a computer's requests for a while after many of them (HTTP 429,
seen on 8 and 18 Dec 2026, also through yt-dlp): that is SubtitlesBlocked. yt-dlp asks for them as a browser would
(curl_cffi, its "impersonation"), as it recommends for YouTube's subtitles.

The subtitles are read in their own yt-dlp call, never with the video download: there, a subtitle that can't be
downloaded fails the whole download (YoutubeDL._write_subtitles), and a video must save whether or not its subtitles
can be read. The subtitle file goes to a temporary folder that is deleted straight after.
"""
from __future__ import annotations

import json
import logging
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

import yt_dlp

from research_agent.fetchers._http import FetchError

from . import downloader

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 20

_VIDEO_ID_PATTERNS = [
    re.compile(r"[?&]v=([0-9A-Za-z_-]{11})"),
    re.compile(r"youtu\.be/([0-9A-Za-z_-]{11})"),
    re.compile(r"/shorts/([0-9A-Za-z_-]{11})"),
]
_ENGLISH = re.compile(r"en(-[A-Za-z]{2,4})?")  # en, en-US, en-GB...; not en-de (German translated to English)
_BLOCKED = re.compile(r"\b429\b|too many requests", re.IGNORECASE)
_BOT_CHECK = re.compile(r"not a bot", re.IGNORECASE)
_VTT_TIMING = re.compile(r"-->|^\d+$|^WEBVTT|^Kind:|^Language:")
_TAG = re.compile(r"<[^>]+>")


class SubtitlesBlocked(FetchError):
    """YouTube refuses subtitle requests from this computer for now: it does so for a while after many of them, and
    every further request can make that last longer."""


class _QuietLog:
    """yt-dlp's own messages go to this module's log at debug level: a problem reaches the caller as an exception."""

    def debug(self, msg: str) -> None:
        logger.debug(msg)

    info = warning = error = debug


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


def choose_track(subtitles: dict | None, automatic_captions: dict | None) -> tuple[str, bool] | None:
    """The English track to read: (its language key, True for YouTube's automatic captions). The uploader's own
    English subtitles first (plain "en" before "en-US" and the like), else YouTube's automatic English captions; None
    when the video has neither."""
    own = sorted((k for k in subtitles or {} if _ENGLISH.fullmatch(k)), key=lambda k: (k != "en", k))
    if own:
        return own[0], False
    if "en" in (automatic_captions or {}):
        return "en", True
    return None


def subtitle_text(raw: str, ext: str) -> str:
    """The words of a subtitle file as one text: json3 (what this module asks for), else a plain WebVTT or SRT read."""
    if ext == "json3":
        events = json.loads(raw).get("events") or []
        parts = ["".join(seg.get("utf8", "") for seg in event.get("segs") or []) for event in events]
    else:
        parts, previous = [], None
        for line in raw.splitlines():
            line = _TAG.sub("", line).strip()
            if line and not _VTT_TIMING.search(line) and line != previous:  # rolling captions repeat their lines
                parts.append(line)
                previous = line
    return " ".join(" ".join(parts).split())


def _problem(error: Exception) -> FetchError:
    """A yt-dlp error as a FetchError with a plain sentence; YouTube refusing as SubtitlesBlocked."""
    reason = str(downloader._download_error(error)) if isinstance(error, yt_dlp.utils.DownloadError) else str(error)
    if _BLOCKED.search(reason):
        return SubtitlesBlocked(
            "YouTube is blocking subtitle requests from this computer for now (too many requests)"
        )
    if _BOT_CHECK.search(reason):
        return SubtitlesBlocked("YouTube asks this computer to confirm it isn't a bot, so subtitles can't be read now")
    first_line = next((line.strip() for line in reason.splitlines() if line.strip()), type(error).__name__)
    return FetchError(f"subtitles could not be read: {first_line}")


def fetch_subtitles(video_url: str) -> Subtitles:
    """The video's English subtitles, or available=False when YouTube has none for it. Raises SubtitlesBlocked when
    YouTube refuses, FetchError when they could not be read this time for another reason."""
    extract_video_id(video_url)  # a link that names no video is a FetchError, as before
    with tempfile.TemporaryDirectory(prefix="video_subtitles_") as folder:
        options = {
            **downloader.ydl_options(str(Path(folder) / "subtitles.%(ext)s"), ffmpeg=False),
            "skip_download": True,
            "ignore_no_formats_error": True,  # only the subtitles are wanted, not a video format
            "subtitlesformat": "json3",
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "logger": _QuietLog(),
            "socket_timeout": TIMEOUT_SECONDS,
        }
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(video_url, download=False)
                track = choose_track(info.get("subtitles"), info.get("automatic_captions"))
                if track is None:
                    return Subtitles(available=False)
                language, automatic = track
                # Only the chosen track is downloaded: one request to the caption service.
                ydl.params.update({"writesubtitles": not automatic, "writeautomaticsub": automatic,
                                   "subtitleslangs": [re.escape(language)]})
                ydl.process_ie_result(info, download=True)
        except (yt_dlp.utils.DownloadError, yt_dlp.utils.ExtractorError) as exc:
            raise _problem(exc) from None
        except Exception as exc:  # anything unexpected from yt-dlp is a failed read, never a crash of the caller
            logger.exception("Reading the subtitles of %s failed", video_url)
            raise FetchError(f"subtitles could not be read ({type(exc).__name__})") from None
        files = sorted(Path(folder).glob("subtitles.*"))
        if not files:
            raise FetchError("subtitles could not be read: yt-dlp wrote no subtitle file")
        try:
            text = subtitle_text(files[0].read_text(encoding="utf-8"), files[0].suffix.lstrip("."))
        except (OSError, ValueError) as exc:
            raise FetchError(f"subtitles could not be read: the subtitle file couldn't be read ({exc})") from None
    return Subtitles(available=bool(text), text=text, language=language)
