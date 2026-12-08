"""Fetches recent uploads (videos and Shorts) from a YouTube channel via its public RSS feed, for the Research
Agent's video selection.

No YouTube Data API key is used: the channel's internal id is resolved from its
public page (handle/user URLs don't expose it directly), then the standard
public feed `youtube.com/feeds/videos.xml?channel_id=...` is read. The feed
lists the channel's latest uploads (YouTube gives about 15).
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import datetime, timezone

import feedparser

from ..models import Source
from ._http import FetchError, get
from .transcript_fetcher import extract_video_id

_CHANNEL_ID_IN_URL = re.compile(r"/channel/(UC[0-9A-Za-z_-]{10,})")
_CHANNEL_ID_IN_PAGE_PATTERNS = [
    re.compile(r'"channelId":"(UC[0-9A-Za-z_-]{10,})"'),
    re.compile(r'"externalId":"(UC[0-9A-Za-z_-]{10,})"'),
    re.compile(r'/channel/(UC[0-9A-Za-z_-]{10,})'),
]


def _resolve_channel_id(url: str, timeout: int) -> str:
    in_url = _CHANNEL_ID_IN_URL.search(url)
    if in_url:
        return in_url.group(1)

    resp = get(url, timeout)
    for pattern in _CHANNEL_ID_IN_PAGE_PATTERNS:
        match = pattern.search(resp.text)
        if match:
            return match.group(1)
    raise FetchError("could not resolve channel id from page")


def _entry_published(entry) -> datetime | None:
    parsed = entry.get("published_parsed")
    if not parsed:
        return None
    return datetime.fromtimestamp(calendar.timegm(parsed), tz=timezone.utc)


@dataclass
class ChannelVideo:
    """One upload in a channel's feed, as YouTube describes it."""

    video_id: str
    url: str
    title: str
    description: str
    thumbnail_url: str | None
    is_short: bool
    published_at: datetime | None
    view_count: int | None
    channel: str  # the video source's name (its category on the Sources page)
    channel_url: str  # the video source's link


def _video_id(entry, link: str) -> str | None:
    if entry.get("yt_videoid"):
        return str(entry["yt_videoid"])
    try:
        return extract_video_id(link)
    except FetchError:
        return None


def _thumbnail(entry, video_id: str) -> str:
    thumbnails = entry.get("media_thumbnail") or []
    if thumbnails and thumbnails[0].get("url"):
        return thumbnails[0]["url"]
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def _views(entry) -> int | None:
    try:
        return int((entry.get("media_statistics") or {}).get("views"))
    except (TypeError, ValueError):
        return None


def fetch_channel_videos(source: Source, timeout: int) -> list[ChannelVideo]:
    """Every upload the channel's feed lists, newest first as YouTube gives them. Raises FetchError when the channel
    can't be read."""
    channel_id = _resolve_channel_id(source.url, timeout)
    feed_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    resp = get(feed_url, timeout)
    parsed = feedparser.parse(resp.content)
    if not parsed.entries:
        raise FetchError("channel feed returned no videos")

    videos = []
    for entry in parsed.entries:
        title = (entry.get("title") or "").strip()
        link = (entry.get("link") or "").strip()
        video_id = _video_id(entry, link) if link else None
        if not title or not video_id:
            continue
        videos.append(
            ChannelVideo(
                video_id=video_id,
                url=link,
                title=title,
                description=(entry.get("summary") or "").strip(),
                thumbnail_url=_thumbnail(entry, video_id),
                is_short="/shorts/" in link,
                published_at=_entry_published(entry),
                view_count=_views(entry),
                channel=source.category,
                channel_url=source.url,
            )
        )
    return videos
