"""Which pages are official Microsoft pages, and which pages are copies of another (the user's rules, 17 Dec 2026).

- A topic's main source is always an official Microsoft page: a page on one of OFFICIAL_SITES or their subdomains
  (www.microsoft.com, techcommunity.microsoft.com, devblogs.microsoft.com, azure.microsoft.com, the Fabric blogs, ...).
  A topic with no such page is not made (improved.py).
- A page with the same title as another page (after its site's name, such as " | Microsoft Community Hub", is cut
  off) is a copy: it adds no fact, so it never becomes a second source of the same topic.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

OFFICIAL_SITES: tuple[str, ...] = ("microsoft.com",)
MIN_COPY_TITLE_CHARS = 25  # a shorter title is too common to call a page a copy when only part of it matches

_SITE_SUFFIX_RE = re.compile(r"\s+\|\s+[^|]*$")  # " | Microsoft Community Hub", " | d365.se"
_FOLD = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-"})
_NOT_WORD_RE = re.compile(r"[^a-z0-9]+")


def host(url: str) -> str:
    """The site of a link, lower case, without "www."."""
    name = (urlparse(url or "").hostname or "").lower()
    return name[4:] if name.startswith("www.") else name


def is_official(url: str) -> bool:
    """Whether a link is on an official Microsoft site (OFFICIAL_SITES or one of their subdomains)."""
    name = host(url)
    return any(name == site or name.endswith("." + site) for site in OFFICIAL_SITES)


def title_key(title: str) -> str:
    """A title as compared for copies: without the site's name at its end, lower case, letters and digits only."""
    text = (title or "").translate(_FOLD).strip()
    while _SITE_SUFFIX_RE.search(text):
        text = _SITE_SUFFIX_RE.sub("", text).strip()
    return _NOT_WORD_RE.sub(" ", text.lower()).strip()


def same_title(a: str, b: str) -> bool:
    """Whether two pages carry the same title (one may be the other cut short, as some sites do)."""
    ka, kb = title_key(a), title_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    shorter, longer = sorted((ka, kb), key=len)
    return len(shorter) >= MIN_COPY_TITLE_CHARS and longer.startswith(shorter)
