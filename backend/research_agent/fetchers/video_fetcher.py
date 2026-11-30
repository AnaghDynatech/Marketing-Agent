"""Fetches recent uploads from a YouTube channel via its public RSS feed.

No YouTube Data API key is used: the channel's internal id is resolved from its
public page (handle/user URLs don't expose it directly), then the standard
public feed `youtube.com/feeds/videos.xml?channel_id=...` is read.
"""
from __future__ import annotations

import calendar
import re
from datetime import datetime, timezone

import feedparser

from ..models import Candidate, Source
from ._http import FetchError, get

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


def fetch_video_candidates(source: Source, limit: int, timeout: int) -> list[Candidate]:
    channel_id = _resolve_channel_id(source.url, timeout)
    feed_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    resp = get(feed_url, timeout)
    parsed = feedparser.parse(resp.content)
    if not parsed.entries:
        raise FetchError("channel feed returned no videos")

    candidates = []
    for entry in parsed.entries[:limit]:
        title = entry.get("title")
        link = entry.get("link")
        if not title or not link:
            continue
        summary = entry.get("summary", "")
        candidates.append(
            Candidate(
                title=title.strip(),
                url=link.strip(),
                source_type="video",
                source_category=source.category,
                origin_url=source.url,
                published_at=_entry_published(entry),
                summary=summary.strip()[:500] if summary else "",
            )
        )
    return candidates
