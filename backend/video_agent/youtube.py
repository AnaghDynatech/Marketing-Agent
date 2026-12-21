"""Reads YouTube for the Video Agent through the YouTube Data API v3, with an API key (YOUTUBE_API_KEY in
backend/.env).

For each YouTube source, two calls:
- channels.list finds the channel from the source's link (@handle, /channel/ id or /user/ name) and gives YouTube's
  own channel name and the channel's uploads list;
- playlistItems.list gives the channel's newest regular videos with title, description and upload date. Shorts are
  never read (Marketing team: video posts are regular YouTube videos only): the list read is the channel's own list of
  regular videos, which YouTube keeps next to its uploads list (see regular_videos_playlist).
For the videos that pass the free title check, videos.list gives the length, the full description and whether the
video is live or still upcoming, for up to 50 videos in one call.

Each call costs 1 unit of the key's daily quota (10,000 units by default), so a run uses about 25 units.

Subtitles don't come from here: the Data API downloads captions only for videos you own (OAuth sign-in), so they are
read with yt-dlp (subtitles.py), only when someone saves a video; a Video Agent run reads none.

The key travels in the request URL, so no error message made here contains a URL or the text of a `requests`
exception (both can carry the key), and those exceptions are not chained.
"""
from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import unquote, urlparse

import requests
from dotenv import dotenv_values

from research_agent.config import BACKEND_DIR
from research_agent.fetchers._http import FetchError
from research_agent.models import Source

API_URL = "https://www.googleapis.com/youtube/v3"
API_KEY_ENV = "YOUTUBE_API_KEY"
UPLOADS_PER_CHANNEL = 15  # the newest uploads read per channel (the API allows up to 50 per call)
DAILY_QUOTA_UNITS = 10_000  # YouTube's default daily quota for a key; each call this module makes costs 1 unit
_IDS_PER_CALL = 50  # videos.list takes at most 50 ids

_CHANNEL_ID = re.compile(r"/channel/(UC[0-9A-Za-z_-]{10,})")
_HANDLE = re.compile(r"/@([^/]+)")
_USER = re.compile(r"/user/([^/]+)")
_ISO_DURATION = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")

MISSING_KEY_MESSAGE = (
    f"The YouTube Data API key is missing. Add {API_KEY_ENV} to backend/.env (a Google Cloud API key with the "
    "YouTube Data API v3 enabled), then run again."
)
# Answers about the key or the quota: every call would fail the same way, so the run stops. Google names the cause in
# error.errors[].reason and error.details[].reason.
_ACCESS_PROBLEMS = {
    "keyInvalid": "The YouTube Data API key is not valid. Check YOUTUBE_API_KEY in backend/.env.",
    "API_KEY_INVALID": "The YouTube Data API key is not valid. Check YOUTUBE_API_KEY in backend/.env.",
    "keyExpired": "The YouTube Data API key has expired. Put a new key in YOUTUBE_API_KEY in backend/.env.",
    "API_KEY_EXPIRED": "The YouTube Data API key has expired. Put a new key in YOUTUBE_API_KEY in backend/.env.",
    "accessNotConfigured": "The YouTube Data API v3 is not enabled in the key's Google Cloud project. Enable it "
                           "under APIs & Services in Google Cloud Console.",
    "SERVICE_DISABLED": "The YouTube Data API v3 is not enabled in the key's Google Cloud project. Enable it under "
                        "APIs & Services in Google Cloud Console.",
    "API_KEY_SERVICE_BLOCKED": "The API key is not allowed to call the YouTube Data API v3. Add it to the key's "
                               "allowed APIs in Google Cloud Console.",
    "ipRefererBlocked": "The API key's restrictions don't allow calls from this computer. Check the key's "
                        "application restrictions in Google Cloud Console.",
    "API_KEY_IP_ADDRESS_BLOCKED": "The API key's restrictions don't allow calls from this computer. Check the key's "
                                  "application restrictions in Google Cloud Console.",
    "API_KEY_HTTP_REFERRER_BLOCKED": "The API key's restrictions don't allow calls from this computer. Check the "
                                     "key's application restrictions in Google Cloud Console.",
    "quotaExceeded": "The YouTube Data API's daily quota for this key is used up. It resets at midnight Pacific Time.",
    "dailyLimitExceeded": "The YouTube Data API's daily quota for this key is used up. It resets at midnight Pacific "
                          "Time.",
}


class YouTubeAccessError(FetchError):
    """The API refused the key or the quota is used up: every call fails the same way, so the run stops."""


@dataclass
class ChannelVideo:
    """One upload of a channel, as YouTube describes it."""

    video_id: str
    url: str
    title: str
    description: str  # the channel's own description under the video
    published_at: datetime | None  # upload date
    channel: str  # YouTube's own name for the channel; the source's name if YouTube gives none


@dataclass
class Channel:
    id: str
    name: str
    uploads_playlist: str


@dataclass
class VideoDetails:
    duration_seconds: int | None  # None while a video is live or upcoming (it has no length yet)
    description: str
    live: str  # none | live | upcoming


def api_key() -> str | None:
    """The key from the environment, or from backend/.env as it is now (so a key added there works without a
    restart)."""
    key = os.getenv(API_KEY_ENV) or dotenv_values(BACKEND_DIR / ".env").get(API_KEY_ENV)
    return (key or "").strip() or None


def channel_query(url: str) -> dict[str, str]:
    """The channels.list parameter that finds the channel a source links to."""
    path = urlparse(url).path
    if match := _CHANNEL_ID.search(path):
        return {"id": match.group(1)}
    if match := _HANDLE.search(path):
        return {"forHandle": "@" + unquote(match.group(1))}
    if match := _USER.search(path):
        return {"forUsername": unquote(match.group(1))}
    raise FetchError("the link doesn't name a channel the YouTube Data API can look up; use the channel's @handle "
                     "or /channel/ link")


def regular_videos_playlist(uploads_playlist: str) -> str:
    """The channel's list of regular videos: its uploads without the Shorts. YouTube keeps it next to every channel's
    uploads list, with "UU" at the start of the id changed to "UULF" (UUSH is the Shorts list). The Data API reads it
    like any other playlist but doesn't document it, so a missing list is an error for that channel, never a reason to
    read the uploads list with its Shorts instead."""
    if not uploads_playlist.startswith("UU"):
        raise FetchError("YouTube gives no list of regular videos (without Shorts) for this channel")
    return "UULF" + uploads_playlist[2:]


def parse_duration(value: str | None) -> int | None:
    """Seconds from an ISO 8601 duration such as PT2M5S; None when it can't be read."""
    match = _ISO_DURATION.match(value or "")
    if not match or not any(match.groups()):
        return None
    days, hours, minutes, seconds = (int(g or 0) for g in match.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _time(value: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None
    except ValueError:
        return None


def _error(resp: requests.Response) -> FetchError:
    try:
        error = (resp.json() or {}).get("error") or {}
    except ValueError:
        error = {}
    reasons = [e.get("reason") for e in error.get("errors") or [] if isinstance(e, dict)]
    reasons += [d.get("reason") for d in error.get("details") or [] if isinstance(d, dict)]
    for reason in reasons:
        if reason in _ACCESS_PROBLEMS:
            return YouTubeAccessError(_ACCESS_PROBLEMS[reason])
    named = next((r for r in reasons if r), None)
    return FetchError(f"the YouTube Data API answered HTTP {resp.status_code}" + (f" ({named})" if named else ""))


class YouTubeClient:
    """The Data API calls of one run. `calls` counts them (each costs 1 quota unit)."""

    def __init__(self, key: str, timeout: int):
        self._key = key
        self._timeout = timeout
        self._lock = threading.Lock()
        self.calls = 0

    def _get(self, endpoint: str, **params: str | int) -> dict:
        with self._lock:
            self.calls += 1
        try:
            resp = requests.get(f"{API_URL}/{endpoint}", params={**params, "key": self._key}, timeout=self._timeout)
        except requests.RequestException as exc:
            # The exception's text names the URL, key included: only its type is kept, and it is not chained.
            raise FetchError(f"the YouTube Data API couldn't be reached ({type(exc).__name__})") from None
        if resp.status_code >= 400:
            raise _error(resp)
        try:
            return resp.json()
        except ValueError:
            raise FetchError("the YouTube Data API sent an answer that isn't JSON") from None

    def channel(self, url: str) -> Channel:
        data = self._get("channels", part="snippet,contentDetails", **channel_query(url))
        items = data.get("items") or []
        if not items:
            raise FetchError("YouTube has no channel for this link")
        item = items[0]
        uploads = ((item.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
        if not uploads:
            raise FetchError("YouTube gives no uploads list for this channel")
        return Channel(item.get("id", ""), ((item.get("snippet") or {}).get("title") or "").strip(), uploads)

    def channel_videos(self, source: Source, limit: int = UPLOADS_PER_CHANNEL) -> list[ChannelVideo]:
        """The channel's newest public regular videos; Shorts are never read. Raises FetchError when the channel can't
        be read."""
        channel = self.channel(source.url)
        try:
            data = self._get("playlistItems", part="snippet,contentDetails",
                             playlistId=regular_videos_playlist(channel.uploads_playlist), maxResults=limit)
        except YouTubeAccessError:
            raise
        except FetchError as exc:
            if "playlistNotFound" in str(exc):  # YouTube has no such list: the channel has only Shorts, or nothing
                raise FetchError("the channel has no public regular videos (Shorts are not read)") from None
            raise
        name = channel.name or source.category
        videos = []
        for item in data.get("items") or []:
            snippet = item.get("snippet") or {}
            details = item.get("contentDetails") or {}
            video_id = details.get("videoId") or (snippet.get("resourceId") or {}).get("videoId")
            title = (snippet.get("title") or "").strip()
            published = details.get("videoPublishedAt")  # missing for private and deleted videos
            if not video_id or not title or not published:
                continue
            videos.append(ChannelVideo(
                video_id=video_id, url=f"https://www.youtube.com/watch?v={video_id}", title=title,
                description=(snippet.get("description") or "").strip(), published_at=_time(published), channel=name,
            ))
        if not videos:
            raise FetchError("the channel has no public regular videos (Shorts are not read)")
        return videos

    def details(self, video_ids: list[str]) -> dict[str, VideoDetails]:
        """Length, full description and live state of each video, by id. A private or removed video is missing."""
        out: dict[str, VideoDetails] = {}
        for start in range(0, len(video_ids), _IDS_PER_CALL):
            chunk = video_ids[start:start + _IDS_PER_CALL]
            data = self._get("videos", part="snippet,contentDetails", id=",".join(chunk))
            for item in data.get("items") or []:
                snippet = item.get("snippet") or {}
                live = snippet.get("liveBroadcastContent") or "none"
                seconds = parse_duration((item.get("contentDetails") or {}).get("duration"))
                out[item.get("id", "")] = VideoDetails(
                    duration_seconds=seconds if live == "none" and seconds else None,  # P0D: no length yet
                    description=(snippet.get("description") or "").strip(),
                    live=live,
                )
        return out
