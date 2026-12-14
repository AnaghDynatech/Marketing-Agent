"""How a blog source is read (research_agent/fetchers/blog_fetcher.py): its feed, and the article pages' metadata when
the feed lacks a date or summary or there is no feed.

Mocks only: the listing page and feed downloads (`get`) and the article page reader (`web_page.read_page`) are
replaced in memory. No network and no database.
"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from research_agent.fetchers import blog_fetcher
from research_agent.fetchers._http import FetchError
from research_agent.models import Candidate, Source

SITE = "https://blog.example.com"
SOURCE = Source("blog", "Sales", f"{SITE}/product/sales/", "IT")


def utc(*parts) -> datetime:
    return datetime(*parts, tzinfo=timezone.utc)


def page(url: str, published: datetime | None, summary: str = "") -> Candidate:
    """What web_page.read_page returns for a page: its metadata as a web_news Candidate."""
    return Candidate(title=f"Page title of {url}", url=url, source_type="web_news",
                     source_category="Web search: blog.example.com", origin_url=f"{SITE}/",
                     published_at=published, summary=summary)


def fetching(responses: dict[str, str], pages: dict[str, Candidate | None]):
    """Patches the downloads: `responses` maps a listing page or feed address to its body (any other address fails
    like an HTTP 404); `pages` maps an article link to what its page's metadata says (missing: unreadable).
    Returns the list of article links opened, in order."""
    opened: list[str] = []

    def get(url, timeout):
        if url not in responses:
            raise FetchError("HTTP 404")
        return SimpleNamespace(content=responses[url].encode(), status_code=200)

    def read_page(url, title_hint=""):
        opened.append(url)
        return pages.get(url)

    stack = [patch.object(blog_fetcher, "get", get), patch.object(blog_fetcher.web_page, "read_page", read_page)]
    for p in stack:
        p.start()
    return opened, stack


@pytest.fixture
def stop_patches():
    started = []
    yield started
    for p in started:
        p.stop()


def feed(*items: str) -> str:
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>Blog</title>{"".join(items)}</channel></rss>'


def item(title: str, link: str, date: str | None = None, summary: str | None = None) -> str:
    return (f"<item><title>{title}</title><link>{link}</link>"
            + (f"<pubDate>{date}</pubDate>" if date else "")
            + (f"<description>{summary}</description>" if summary else "") + "</item>")


LISTING = f"""<html><body>
<a class="skip-link" href="#main">Skip to main content on this page</a>
<header><nav>
  <a href="/what-is-it/">What is Dynamics 365? An overview</a>
  <a href="/free-trial/">Try our products for free today</a>
</nav></header>
<main id="main">
  <a href="{SITE}/product/sales/?msockid=1">This page again, with a tracking id</a>
  <article><header><h2><a href="/2026/12/08/whats-new-in-sales/">What's new in Sales this month</a></h2></header></article>
  <div class="card"><a href="/2024/02/15/old-featured-post/">An old featured post from 2024</a></div>
  <article><h2><a href="/2026/12/10/new-agent-for-sales/">Introducing the new agent for Sales</a></h2>
    <time datetime="2026-12-10">December 10</time></article>
  <div class="card"><a href="/posts/agent-ready-platform/">An agent-ready business platform</a>
    <time datetime="2026-11-20">November 20</time></div>
  <a href="https://twitter.com/intent/tweet?url={SITE}/2026/12/10/new-agent-for-sales/">Share this on Twitter now</a>
  <a href="/customers/stories/">Customer stories and case studies</a>
  <a href="/2026/12/10/new-agent-for-sales/#comments">Introducing the new agent for Sales</a>
</main>
<footer><a href="/privacy/">Privacy and cookies statement</a></footer>
</body></html>"""


def test_a_feed_with_dates_and_summaries_opens_no_article_page(stop_patches):
    body = feed(item("A", f"{SITE}/a/", "Wed, 09 Dec 2026 16:00:00 +0000", "Summary A"),
                item("B", f"{SITE}/b/", "Mon, 07 Dec 2026 08:00:00 +0000", "Summary B"))
    opened, stack = fetching({SOURCE.url: "<html></html>", SOURCE.url + "feed/": body}, {})
    stop_patches.extend(stack)

    got = blog_fetcher.fetch_blog_candidates(SOURCE, 5, 15)

    assert [(c.title, c.published_at, c.summary) for c in got] == [
        ("A", utc(2026, 12, 9, 16), "Summary A"), ("B", utc(2026, 12, 7, 8), "Summary B")]
    assert opened == []


def test_a_feed_entry_without_a_date_or_summary_gets_them_from_its_page_then_from_its_link(stop_patches):
    body = feed(
        item("Dated by its page", f"{SITE}/posts/one/", summary="Feed summary"),
        item("Dated by its link", f"{SITE}/2026/12/03/two/", summary="Feed summary"),
        item("No date anywhere", f"{SITE}/posts/three/"),
        item("No summary", f"{SITE}/posts/four/", "Fri, 04 Dec 2026 10:00:00 +0000"),
    )
    pages = {
        f"{SITE}/posts/one/": page(f"{SITE}/posts/one/", utc(2026, 12, 9, 16), "Page summary one"),
        f"{SITE}/2026/12/03/two/": page(f"{SITE}/2026/12/03/two/", None),  # page has no date in its metadata
        f"{SITE}/posts/three/": None,  # page can't be read
        f"{SITE}/posts/four/": page(f"{SITE}/posts/four/", utc(2025, 1, 1), "Page summary four"),
    }
    opened, stack = fetching({SOURCE.url + "feed/": body}, pages)
    stop_patches.extend(stack)

    got = {c.title: c for c in blog_fetcher.fetch_blog_candidates(SOURCE, 5, 15)}

    assert got["Dated by its page"].published_at == utc(2026, 12, 9, 16)
    assert got["Dated by its page"].summary == "Feed summary"  # the feed's own summary is kept
    assert got["Dated by its link"].published_at == utc(2026, 12, 3)
    assert got["No date anywhere"].published_at is None  # the pipeline leaves it out
    assert got["No summary"].published_at == utc(2026, 12, 4, 10)  # the feed's own date is kept
    assert got["No summary"].summary == "Page summary four"
    assert sorted(opened) == sorted(pages)


def test_with_no_feed_only_article_links_are_opened_and_the_newest_dated_ones_kept(stop_patches):
    pages = {
        f"{SITE}/2026/12/10/new-agent-for-sales/": page("x", utc(2026, 12, 10, 16), "About the new agent"),
        f"{SITE}/2026/12/08/whats-new-in-sales/": page("x", None, "This month's changes"),  # date from its link
        f"{SITE}/2024/02/15/old-featured-post/": page("x", utc(2024, 2, 15, 18), "Old"),
        f"{SITE}/posts/agent-ready-platform/": page("x", utc(2026, 11, 20, 9), "Platform"),
    }
    opened, stack = fetching({SOURCE.url: LISTING}, pages)
    stop_patches.extend(stack)

    got = blog_fetcher.fetch_blog_candidates(SOURCE, 3, 15)

    # Menus, header, footer, the page itself, a place on a page (#comments), other sites and links that don't look
    # like articles (customer stories) are never opened.
    assert sorted(opened) == sorted(pages)
    assert [(c.title, c.published_at, c.summary) for c in got] == [
        ("Introducing the new agent for Sales", utc(2026, 12, 10, 16), "About the new agent"),
        ("What's new in Sales this month", utc(2026, 12, 8), "This month's changes"),
        ("An agent-ready business platform", utc(2026, 11, 20, 9), "Platform"),
    ]
    assert {(c.source_type, c.source_category, c.origin_url) for c in got} == {("blog", "Sales", SOURCE.url)}


def test_with_no_feed_a_page_that_cannot_be_read_still_counts_when_its_link_has_a_date(stop_patches):
    opened, stack = fetching({SOURCE.url: LISTING}, {})  # every article page is unreadable
    stop_patches.extend(stack)

    got = blog_fetcher.fetch_blog_candidates(SOURCE, 5, 15)

    assert [(c.url, c.published_at, c.summary) for c in got] == [
        (f"{SITE}/2026/12/10/new-agent-for-sales/", utc(2026, 12, 10), ""),
        (f"{SITE}/2026/12/08/whats-new-in-sales/", utc(2026, 12, 8), ""),
        (f"{SITE}/2024/02/15/old-featured-post/", utc(2024, 2, 15), ""),
    ]


def test_a_page_of_menus_and_product_pages_is_a_source_with_no_dated_article():
    listing = """<html><body><main>
      <a href="/copilot/products/managed-runtime">Copilot Managed Runtime product</a>
      <a href="/copilot/pricing/business">Plans and pricing for business</a>
    </main></body></html>"""
    pages = {f"{SITE}/copilot/products/managed-runtime": page("x", None, "A product"),
             f"{SITE}/copilot/pricing/business": page("x", None, "Prices")}
    opened, stack = fetching({SOURCE.url: listing}, pages)
    try:
        with pytest.raises(FetchError, match="none of the 2 links opened on the page has a publish date"):
            blog_fetcher.fetch_blog_candidates(SOURCE, 5, 15)
    finally:
        for p in stack:
            p.stop()
    assert sorted(opened) == sorted(pages)  # with no article-looking link, the other links are tried


def test_a_page_with_no_usable_link_says_so():
    opened, stack = fetching({SOURCE.url: "<html><body><nav><a href='/a-menu-entry/'>A menu entry link</a></nav>"
                                          "</body></html>"}, {})
    try:
        with pytest.raises(FetchError, match="no RSS feed and no article links found on page"):
            blog_fetcher.fetch_blog_candidates(SOURCE, 5, 15)
    finally:
        for p in stack:
            p.stop()
    assert opened == []


def test_a_post_linked_several_times_takes_its_heading_text_else_its_longest(stop_patches):
    listing = """<html><body><main>
      <div class="card"><a href="/2026/12/01/first/">Link copied to clipboard!</a>
        <h3><a href="/2026/12/01/first/">The first real post title</a></h3></div>
      <div class="card"><a href="/2026/12/02/second/">Read more about this one</a>
        <a href="/2026/12/02/second/">The second post, its full and longer title</a></div>
    </main></body></html>"""
    opened, stack = fetching({SOURCE.url: listing}, {})
    stop_patches.extend(stack)

    got = blog_fetcher.fetch_blog_candidates(SOURCE, 5, 15)

    assert [c.title for c in got] == ["The second post, its full and longer title", "The first real post title"]
    assert len(opened) == 2  # each post is opened once


def test_a_button_text_is_replaced_by_the_page_title_but_a_headline_is_kept(stop_patches):
    copied = f"{SITE}/2024/02/15/sales-enhanced-overview/"
    headline = f"{SITE}/2026/12/08/whats-new-dynamics-365-commerce/"
    listing = f"""<html><body><main>
      <div class="card"><a href="{copied}">Link copied to clipboard!</a></div>
      <div class="card"><a href="{headline}">What's new in Dynamics 365 Commerce: profitable growth</a></div>
    </main></body></html>"""
    pages = {copied: page(copied, utc(2024, 2, 15), "Old"), headline: page(headline, utc(2026, 12, 8), "New")}
    pages[copied].title = "Dynamics 365 Sales: Enhanced overview - Microsoft Dynamics 365 Blog"
    pages[headline].title = "What's new in Dynamics 365 Commerce"  # shorter than the blog's headline
    opened, stack = fetching({SOURCE.url: listing}, pages)
    stop_patches.extend(stack)

    got = blog_fetcher.fetch_blog_candidates(SOURCE, 5, 15)

    assert [c.title for c in got] == ["What's new in Dynamics 365 Commerce: profitable growth",
                                      "Dynamics 365 Sales: Enhanced overview - Microsoft Dynamics 365 Blog"]


def test_with_no_feed_at_most_three_links_per_article_asked_for_are_opened(stop_patches):
    cards = "".join(f'<article><a href="/2026/11/{d:02d}/post-{d}/">Post number {d} of this blog</a></article>'
                    for d in range(1, 29))
    opened, stack = fetching({SOURCE.url: f"<html><body><main>{cards}</main></body></html>"}, {})
    stop_patches.extend(stack)

    got = blog_fetcher.fetch_blog_candidates(SOURCE, 5, 15)

    assert len(opened) == 15
    assert [c.published_at.day for c in got] == [15, 14, 13, 12, 11]


@pytest.mark.parametrize("url, expected", [
    ("https://x.example/blog/2026/12/10/post/", utc(2026, 12, 10)),
    ("https://x.example/2026/02/31/post", None),  # no such day
    ("https://x.example/blog/post-2026-12-10/", None),
    ("https://x.example/2026/12/", None),
])
def test_a_date_is_read_from_a_link_only_when_it_is_a_whole_day(url, expected):
    assert blog_fetcher.date_in_link(url) == expected


# ====================================================== publish dates only, never the day an article was last edited

def atom(*entries: str) -> str:
    return ('<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Blog</title>'
            f'<updated>2026-12-10T10:00:00Z</updated>{"".join(entries)}</feed>')


def atom_entry(title: str, link: str, published: str | None = None, updated: str | None = None) -> str:
    return (f'<entry><title>{title}</title><link href="{link}"/>'
            + (f"<published>{published}</published>" if published else "")
            + (f"<updated>{updated}</updated>" if updated else "") + "<summary>Its summary</summary></entry>")


def rss_dublin_core(*items: str) -> str:
    return ('<?xml version="1.0"?><rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            f'xmlns:dcterms="http://purl.org/dc/terms/"><channel><title>Blog</title>{"".join(items)}</channel></rss>')


def test_an_atom_entrys_updated_date_is_never_used_as_its_publish_date(stop_patches):
    edited = "2026-12-10T10:00:00Z"  # yesterday's edit: it must never make these articles look new
    body = atom(
        atom_entry("Published, then edited", f"{SITE}/posts/one/", "2026-11-01T10:00:00Z", edited),
        atom_entry("Edited only, its page has a date", f"{SITE}/posts/two/", updated=edited),
        atom_entry("Edited only, its link has a date", f"{SITE}/2026/11/20/three/", updated=edited),
        atom_entry("Edited only, no other date", f"{SITE}/posts/four/", updated=edited),
    )
    pages = {f"{SITE}/posts/two/": page(f"{SITE}/posts/two/", utc(2026, 10, 5)),
             f"{SITE}/2026/11/20/three/": None,                       # can't be read
             f"{SITE}/posts/four/": page(f"{SITE}/posts/four/", None)}  # no date in its metadata
    opened, stack = fetching({SOURCE.url + "feed/": body}, pages)
    stop_patches.extend(stack)

    got = {c.title: c.published_at for c in blog_fetcher.fetch_blog_candidates(SOURCE, 5, 15)}

    assert got == {"Published, then edited": utc(2026, 11, 1, 10),          # its publish date, not the edit
                   "Edited only, its page has a date": utc(2026, 10, 5),    # the page's publish date
                   "Edited only, its link has a date": utc(2026, 11, 20),
                   "Edited only, no other date": None}                      # the pipeline leaves it out
    assert sorted(opened) == sorted(pages)  # the entry with a publish date opens no page


def test_a_feed_dated_by_dc_date_keeps_it_as_the_publish_date(stop_patches):
    body = rss_dublin_core(f"<item><title>A</title><link>{SITE}/posts/a/</link>"
                           "<dc:date>2026-12-08T10:00:00Z</dc:date><description>Summary A</description></item>")
    opened, stack = fetching({SOURCE.url + "feed/": body}, {})
    stop_patches.extend(stack)

    (got,) = blog_fetcher.fetch_blog_candidates(SOURCE, 5, 15)

    assert got.published_at == utc(2026, 12, 8, 10) and opened == []


def test_dc_date_is_not_trusted_in_a_feed_that_also_carries_edited_dates(stop_patches):
    # feedparser keeps one "updated" date per entry, and here the edit date overwrites dc:date.
    body = rss_dublin_core(f"<item><title>A</title><link>{SITE}/posts/a/</link>"
                           "<dc:date>2026-11-02T10:00:00Z</dc:date>"
                           "<dcterms:modified>2026-12-09T10:00:00Z</dcterms:modified>"
                           "<description>Summary A</description></item>")
    opened, stack = fetching({SOURCE.url + "feed/": body}, {f"{SITE}/posts/a/": page(f"{SITE}/posts/a/", utc(2026, 11, 2))})
    stop_patches.extend(stack)

    (got,) = blog_fetcher.fetch_blog_candidates(SOURCE, 5, 15)

    assert got.published_at == utc(2026, 11, 2) and opened == [f"{SITE}/posts/a/"]  # from its page instead


@pytest.mark.parametrize("text, trusted", [
    ("<item><dc:date>x</dc:date></item>", True),
    ("<sy:updatePeriod>hourly</sy:updatePeriod><item><dc:date>x</dc:date></item>", True),  # not an edited date
    ("<item><dc:date>x</dc:date><atom:updated>x</atom:updated></item>", False),
    ("<feed><updated>x</updated><entry><dc:date>x</dc:date></entry></feed>", False),  # Atom: never
    ("<item><pubDate>x</pubDate></item>", False),  # no dc:date: nothing to trust (pubDate is used as it is)
])
def test_an_updated_date_is_trusted_only_when_it_can_only_come_from_dc_date(text, trusted):
    assert blog_fetcher._dc_date_is_publish_date(text.encode()) is trusted
