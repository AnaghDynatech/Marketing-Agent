"""Fetches recent posts from a blog source: RSS feed first, HTML scrape fallback."""
from __future__ import annotations

import calendar
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import feedparser
from bs4 import BeautifulSoup

from ..models import Candidate, Source
from ._http import FetchError, get

_FEED_SUFFIXES = ["", "feed/", "feed", "?feed=rss2"]


def _candidate_feed_urls(url: str) -> list[str]:
    urls = []
    for suffix in _FEED_SUFFIXES:
        urls.append(urljoin(url if url.endswith("/") else url + "/", suffix))
    return list(dict.fromkeys(urls))


def _entry_published(entry) -> datetime | None:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed:
        return None
    return datetime.fromtimestamp(calendar.timegm(parsed), tz=timezone.utc)


def _entry_summary(entry) -> str:
    raw = entry.get("summary", "")
    return BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)[:500]


def _from_feed(source: Source, limit: int, timeout: int) -> list[Candidate]:
    for feed_url in _candidate_feed_urls(source.url):
        try:
            resp = get(feed_url, timeout)
        except FetchError:
            continue
        parsed = feedparser.parse(resp.content)
        if not parsed.entries:
            continue
        candidates = []
        for entry in parsed.entries[:limit]:
            title = entry.get("title")
            link = entry.get("link")
            if not title or not link:
                continue
            candidates.append(
                Candidate(
                    title=title.strip(),
                    url=link.strip(),
                    source_type="blog",
                    source_category=source.category,
                    origin_url=source.url,
                    published_at=_entry_published(entry),
                    summary=_entry_summary(entry),
                )
            )
        if candidates:
            return candidates
    return []


def _from_html(source: Source, limit: int, timeout: int) -> list[Candidate]:
    resp = get(source.url, timeout)
    soup = BeautifulSoup(resp.content, "html.parser")
    domain = urlparse(source.url).netloc

    seen: set[str] = set()
    candidates: list[Candidate] = []
    for a in soup.find_all("a", href=True):
        href = urljoin(source.url, a["href"])
        if urlparse(href).netloc != domain:
            continue
        text = a.get_text(" ", strip=True)
        if not (15 <= len(text) <= 160):
            continue
        if href in seen:
            continue
        seen.add(href)
        candidates.append(
            Candidate(
                title=text,
                url=href,
                source_type="blog",
                source_category=source.category,
                origin_url=source.url,
                published_at=None,
                summary="",
            )
        )
        if len(candidates) >= limit:
            break
    return candidates


def fetch_blog_candidates(source: Source, limit: int, timeout: int) -> list[Candidate]:
    candidates = _from_feed(source, limit, timeout)
    if candidates:
        return candidates
    candidates = _from_html(source, limit, timeout)
    if candidates:
        return candidates
    raise FetchError("no RSS feed and no article links found on page")
