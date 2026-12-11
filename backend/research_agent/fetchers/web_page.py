"""Reads one page found by the web search: its real title, summary and publish date.

The download goes through the Content Agent's safe reader (content_agent/llm_client.py `_download`): public sites
only, every redirect checked, HTML only, at most 1.5 MB. So a link from a search result can never make the server
open an internal address. It waits up to PAGE_TIMEOUT_SECONDS for each step (the Content Agent itself waits 10 s):
Tech Community pages often take 5 to 15 s before they start to arrive.

The date comes from the page itself (its article:published_time / datePublished tags), never from the model: a page
whose date can't be read is returned without one, and the pipeline then leaves it out (Marketing's 15-day rule).
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from html import unescape
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from ..models import Candidate

logger = logging.getLogger(__name__)

WEB_CATEGORY = "Web search"
MAX_SUMMARY_CHARS = 500
PAGE_TIMEOUT_SECONDS = 25  # pages are read in parallel, so a slow one delays the run by at most this

# <meta> tags that carry a page's publish date, most specific first.
_DATE_META = [
    ("property", "article:published_time"),
    ("property", "og:article:published_time"),
    ("name", "article:published_time"),
    ("name", "article.published"),
    ("name", "publish-date"),
    ("name", "publishdate"),
    ("name", "pubdate"),
    ("name", "date"),
    ("name", "dc.date"),
    ("name", "dc.date.issued"),
    ("name", "parsely-pub-date"),
    ("name", "sailthru.date"),
    ("name", "ms.date"),  # Microsoft Learn: the article's date, shown at the top of the page
]
# A "modified" or "updated" date is never used: an old article edited yesterday is still an old article.

# Dates written out instead of ISO 8601, only in forms that can't be misread.
_TEXT_DATE_FORMATS = (
    "%m/%d/%Y, %I:%M:%S %p",  # US style with a time, as Tech Community writes datePublished: "11/17/2026, 6:15:00 PM"
    "%m/%d/%Y, %I:%M %p",
    "%B %d, %Y",  # December 8, 2026
    "%b %d, %Y",  # Dec 8, 2026
    "%d %B %Y",  # 8 December 2026
    "%d %b %Y",  # 8 Dec 2026
)


def parse_date(value: object) -> datetime | None:
    """A date or date-time as an aware datetime (UTC when the text names no zone): ISO 8601, or one of the clear
    written forms above. None for anything else, such as "05/12/2026" (5 December or 12 May?)."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = " ".join(value.split())
    for candidate in (text, text.replace("Z", "+00:00"), text[:10]):
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError:
            continue
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    for fmt in _TEXT_DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _json_ld_dates(soup: BeautifulSoup):
    def walk(node):
        if isinstance(node, dict):
            if "datePublished" in node:
                yield node["datePublished"]
            for value in node.values():
                yield from walk(value)
        elif isinstance(node, list):
            for value in node:
                yield from walk(value)

    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        yield from walk(data)


def published_date(soup: BeautifulSoup) -> datetime | None:
    """The page's own publish date, from its meta tags, its structured data or a datePublished element."""
    for attr, value in _DATE_META:
        tag = soup.find("meta", attrs={attr: re.compile(rf"^{re.escape(value)}$", re.IGNORECASE)})
        found = parse_date(tag.get("content") if tag else None)
        if found:
            return found
    for value in _json_ld_dates(soup):
        found = parse_date(value)
        if found:
            return found
    tag = soup.find(attrs={"itemprop": "datePublished"})
    if tag:
        found = parse_date(tag.get("content") or tag.get("datetime") or tag.get_text(strip=True))
        if found:
            return found
    return None


def _meta(soup: BeautifulSoup, *keys: tuple[str, str]) -> str:
    for attr, value in keys:
        tag = soup.find("meta", attrs={attr: re.compile(rf"^{re.escape(value)}$", re.IGNORECASE)})
        content = (tag.get("content") or "").strip() if tag else ""
        if content:
            return content
    return ""


def page_candidate(html: str, url: str, title_hint: str = "") -> Candidate:
    """A Candidate (type web_news) from a page's HTML: title, summary (its description) and publish date."""
    soup = BeautifulSoup(html, "html.parser")
    title = (_meta(soup, ("property", "og:title"), ("name", "twitter:title"))
             or (soup.title.get_text(" ", strip=True) if soup.title else "") or title_hint or url)
    summary = _meta(soup, ("property", "og:description"), ("name", "description"), ("name", "twitter:description"))
    host = urlparse(url).netloc.lower().removeprefix("www.")
    return Candidate(
        title=_clean(title)[:300],
        url=url,
        source_type="web_news",
        source_category=f"{WEB_CATEGORY}: {host}",
        origin_url=f"https://{host}/",
        published_at=published_date(soup),
        summary=_clean(summary)[:MAX_SUMMARY_CHARS],
    )


def _clean(text: str) -> str:
    """One line of plain text. Some sites encode their meta text twice, so "&nbsp;" is still left after parsing."""
    return re.sub(r"\s+", " ", unescape(text)).strip()


def read_page(url: str, title_hint: str = "") -> Candidate | None:
    """Downloads and reads one page; None when it can't be read (refused, not HTML, error). Never raises."""
    from content_agent.llm_client import _download  # imported here: content_agent imports research_agent.config

    try:
        got = _download(url.strip(), timeout=PAGE_TIMEOUT_SECONDS)
        if got is None:
            return None
        body, charset, final_url = got
        try:
            html = body.decode(charset, errors="replace")
        except LookupError:
            html = body.decode("utf-8", errors="replace")
        return page_candidate(html, final_url, title_hint)
    except Exception:  # noqa: BLE001 - one unreadable page must never break the run
        logger.exception("Could not read web page %s", url)
        return None
