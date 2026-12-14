"""Fetches recent posts from a blog source: its RSS feed first; when it has none, the article links on its page.

Dates come from the blog itself, never from the model, and are always PUBLISH dates (an old article edited yesterday
is still an old article):
- Feed: each entry's own publish date (see `_feed_date`) and summary. An entry without one (or without a summary)
  gets it from its article page's metadata (article:published_time, datePublished; see fetchers/web_page.py), else
  from a date in its link (/2026/12/10/). An entry with none of these stays undated and the pipeline leaves it out.
- No feed: the links on the page that may be articles are opened (menus, header, footer, other sites and the page
  itself are skipped first; when some links look like articles, by a date in the link or by sitting in an <article>
  or next to a <time>, only those). A link counts only if its page has a publish date in its metadata or its link
  has one; product, pricing and other pages without a date are dropped. The newest come first.
Article pages are read with the Content Agent's safe download (fetchers/web_page.py `read_page`): public sites only,
HTML only, at most 1.5 MB.
"""
from __future__ import annotations

import calendar
import concurrent.futures
import re
from datetime import datetime, timezone
from urllib.parse import urldefrag, urljoin, urlparse

import feedparser
from bs4 import BeautifulSoup

from ..models import Candidate, Source
from . import web_page
from ._http import FetchError, get

_FEED_SUFFIXES = ["", "feed/", "feed", "?feed=rss2"]
PAGE_READERS = 4  # article pages of one source read at the same time (several sources are read at once too)
MIN_LINKS_OPENED = 10  # with no feed, up to max(this, 3 x the articles asked for) links are opened
LINKS_PER_ARTICLE = 3
_DATE_IN_LINK = re.compile(r"/(20\d\d)/(0[1-9]|1[0-2])/(0[1-9]|[12]\d|3[01])(?:/|$)")
# Where a site keeps its menus, banner, sidebar and footer. A <header> inside an <article> is the article's own title,
# so a link there counts as the article's.
_PAGE_FURNITURE = {"nav", "header", "footer", "aside"}
_FURNITURE_ROLES = {"navigation", "banner", "contentinfo"}


def _candidate_feed_urls(url: str) -> list[str]:
    urls = []
    for suffix in _FEED_SUFFIXES:
        urls.append(urljoin(url if url.endswith("/") else url + "/", suffix))
    return list(dict.fromkeys(urls))


# feedparser files a feed's date tags under two names. `published`: <pubDate> (RSS), <published> and <issued> (Atom),
# dcterms:issued; all are publish dates. `updated`: <updated> and <modified> (Atom), dcterms:modified and atom:updated,
# which are when the article was last EDITED, and also dc:date, which is a publish date. So an "updated" date can be
# trusted only in a feed whose only date tag of that kind is dc:date (RSS 1.0 and some RSS 2.0 feeds date their
# entries that way); in every other feed it is never used.
_DC_DATE_TAG = re.compile(rb"<dc:date[\s>]")
_EDITED_DATE_TAG = re.compile(rb"<(?:[A-Za-z][\w.-]*:)?(?:updated|modified)[\s>]")


def _dc_date_is_publish_date(raw_feed: bytes) -> bool:
    """True when the feed's "updated" dates can only come from dc:date (see above). Any edited-date tag anywhere in the
    feed (an Atom feed always has one) makes them untrustworthy for every entry."""
    return bool(_DC_DATE_TAG.search(raw_feed)) and not _EDITED_DATE_TAG.search(raw_feed)


def _feed_date(entry, dc_date_is_publish_date: bool) -> datetime | None:
    """The entry's publish date as the feed gives it: its `published` date; else, in a feed dated by dc:date only, its
    `updated` date (which then came from dc:date). Never an edited date: an entry without a publish date gets one from
    its article page or its link instead (`_fill_from_pages`)."""
    parsed = entry.get("published_parsed") or (entry.get("updated_parsed") if dc_date_is_publish_date else None)
    if not parsed:
        return None
    return datetime.fromtimestamp(calendar.timegm(parsed), tz=timezone.utc)


def _entry_summary(entry) -> str:
    raw = entry.get("summary", "")
    return BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)[:500]


def date_in_link(url: str) -> datetime | None:
    """The day written in a link's path, such as .../2026/12/10/..., as midnight UTC; None when there is none."""
    match = _DATE_IN_LINK.search(urlparse(url).path)
    if not match:
        return None
    try:
        return datetime(int(match[1]), int(match[2]), int(match[3]), tzinfo=timezone.utc)
    except ValueError:  # such as 31 February
        return None


def _read_pages(urls: list[str]) -> dict[str, Candidate]:
    """link -> what its page's metadata says (title, summary, publish date); pages that can't be read are left out."""
    urls = list(dict.fromkeys(urls))
    if not urls:
        return {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(PAGE_READERS, len(urls))) as pool:
        pages = list(pool.map(web_page.read_page, urls))
    return {url: page for url, page in zip(urls, pages) if page is not None}


def _from_feed(source: Source, limit: int, timeout: int) -> list[Candidate]:
    for feed_url in _candidate_feed_urls(source.url):
        try:
            resp = get(feed_url, timeout)
        except FetchError:
            continue
        parsed = feedparser.parse(resp.content)
        if not parsed.entries:
            continue
        dc_dated = _dc_date_is_publish_date(resp.content)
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
                    published_at=_feed_date(entry, dc_dated),
                    summary=_entry_summary(entry),
                )
            )
        if candidates:
            return candidates
    return []


def _fill_from_pages(candidates: list[Candidate]) -> list[Candidate]:
    """Feed entries without a date or a summary get them from their article page's metadata; a date still missing
    comes from the link itself when it has one. Entries the feed gave both are not opened."""
    missing = [c for c in candidates if c.published_at is None or not c.summary]
    pages = _read_pages([c.url for c in missing])
    for c in missing:
        page = pages.get(c.url)
        if c.published_at is None:
            c.published_at = (page.published_at if page else None) or date_in_link(c.url)
        if not c.summary and page:
            c.summary = page.summary
    return candidates


def _in_page_furniture(a) -> bool:
    """True for a link in the site's menus, header, sidebar or footer; never for a link inside an <article> (its own
    <header> holds its title)."""
    if a.find_parent("article") is not None:
        return False
    return any(parent.name in _PAGE_FURNITURE or parent.get("role") in _FURNITURE_ROLES for parent in a.parents)


def _looks_like_article(a, href: str) -> bool:
    """A date in the link, inside an <article>, or in a card with its own date: the nearest container (up to 3
    levels) that holds a <time> holds just that one; a container with several is the whole list, not a card."""
    if date_in_link(href) or a.find_parent("article") is not None:
        return True
    for parent in list(a.parents)[:3]:
        times = parent.find_all("time", limit=2)
        if times:
            return len(times) == 1
    return False


def _article_links(html: bytes | str, page_url: str) -> list[tuple[str, str]]:
    """(link, text) of the links on a blog's page that may be articles, in page order: same site, not the page itself
    or a place on it (#...), not in its menus, header or footer, with 15 to 200 characters of text. When some of them
    look like articles, only those. A post linked several times (title, image, "Read more", a share button) gets the
    text of its heading link, else its longest text."""
    soup = BeautifulSoup(html, "html.parser")
    page = urlparse(page_url)
    found: dict[str, dict] = {}  # link -> {"texts": [(in a heading, text)], "article": bool}, in page order
    for a in soup.find_all("a", href=True):
        href, _ = urldefrag(urljoin(page_url, a["href"].strip()))
        parsed = urlparse(href)
        if parsed.scheme not in ("http", "https") or parsed.netloc.lower() != page.netloc.lower():
            continue
        if parsed.path.rstrip("/") == page.path.rstrip("/") or _in_page_furniture(a):
            continue
        text = " ".join(a.get_text(" ", strip=True).split()) or (a.get("title") or a.get("aria-label") or "").strip()
        if not 15 <= len(text) <= 200:
            continue
        entry = found.setdefault(href, {"texts": [], "article": False})
        entry["texts"].append((a.find_parent(["h1", "h2", "h3", "h4", "h5", "h6"]) is not None, text))
        entry["article"] = entry["article"] or _looks_like_article(a, href)
    links = [(href, max(e["texts"], key=lambda t: (t[0], len(t[1])))[1], e["article"]) for href, e in found.items()]
    articles = [link for link in links if link[2]]
    return [(href, text) for href, text, _ in (articles or links)]


def _names_the_post(text: str, href: str) -> bool:
    """True when the link text shares a word (4+ letters) with the link's address, as a post's headline does; a
    button's text ("Link copied to clipboard!", "Read more") does not."""
    path = urlparse(href).path.lower()
    return any(word in path for word in re.findall(r"[a-z0-9]{4,}", text.lower()))


def _from_html(source: Source, limit: int, timeout: int) -> list[Candidate]:
    resp = get(source.url, timeout)
    links = _article_links(resp.content, source.url)
    if not links:
        raise FetchError("no RSS feed and no article links found on page")
    links = links[: max(MIN_LINKS_OPENED, LINKS_PER_ARTICLE * limit)]
    pages = _read_pages([href for href, _ in links])
    candidates = []
    for href, text in links:
        page = pages.get(href)
        published = (page.published_at if page else None) or date_in_link(href)
        if published is None:
            continue
        page_title = page.title if page and page.title and page.title != page.url else ""
        candidates.append(
            Candidate(
                # The blog's own headline; the page's title only when the link's text isn't one.
                title=text if _names_the_post(text, href) or not page_title else page_title,
                url=href,
                source_type="blog",
                source_category=source.category,
                origin_url=source.url,
                published_at=published,
                summary=page.summary if page else "",
            )
        )
    if not candidates:
        raise FetchError(f"no RSS feed, and none of the {len(links)} links opened on the page has a publish date")
    candidates.sort(key=lambda c: c.published_at, reverse=True)  # stable: the page's order on equal dates
    return candidates[:limit]


def fetch_blog_candidates(source: Source, limit: int, timeout: int) -> list[Candidate]:
    """Up to `limit` of the source's newest articles. FetchError when the source gives none (see the module notes)."""
    candidates = _from_feed(source, limit, timeout)
    if candidates:
        return _fill_from_pages(candidates)
    return _from_html(source, limit, timeout)
