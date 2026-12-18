"""An article whose page cannot be read is read from its blog's feed (18 Dec 2026): every page of the Fabric Updates
Blog answers HTTP 403, while its feed carries each article in full. No network, no real database, no model: downloads
are fakes, the database is in memory and the model is a fake that returns a prepared answer."""
from __future__ import annotations

import contextlib
import socket

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, Industry, Source, SourceItem, Topic
from app.routers import content as content_router
from content_agent import llm_client as lc
from content_agent.llm_client import SourcePage, read_article_from_feed, read_post_sources

BLOG = "https://blog.fabric.microsoft.com/en/blog"
ARTICLE = ("https://community.fabric.microsoft.com/t5/Fabric-Updates-Blog/"
           "Use-Google-BigQuery-data-with-Power-BI-through-Microsoft-Fabric/ba-p/5449302")
OTHER = "https://community.fabric.microsoft.com/t5/Fabric-Updates-Blog/Another-post/ba-p/5468365"
PARAGRAPH = ("Mirroring for Google BigQuery copies your BigQuery tables into OneLake in near real time, so Power BI "
             "reports read them without extra pipelines or copies to manage. ")
FULL = "<h2>What is new in mirroring</h2>" + "".join(f"<p>{PARAGRAPH}Step {i} explains the setup.</p>" for i in range(12))
TEASER = "<p>Mirroring for Google BigQuery is now in preview. Read the full post for details.</p>"


def _rss(*items: tuple[str, str, str]) -> bytes:
    """An RSS feed of (link, title, description HTML) items, as the Fabric blog's feed sends it."""
    body = "".join(
        f"<item><title>{title}</title><link>{link}</link><description><![CDATA[{html}]]></description>"
        "<pubDate>Thu, 10 Dec 2026 17:00:00 GMT</pubDate></item>"
        for link, title, html in items
    )
    return (f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>Fabric Updates Blog</title>'
            f"{body}</channel></rss>").encode("utf-8")


FEED = _rss((ARTICLE, "Use Google BigQuery data with Power BI through Microsoft Fabric", FULL),
            (OTHER, "Another post", TEASER))


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Any connection fails the test, and each test starts with no feed kept from an earlier one."""
    def guarded(self, address):
        raise AssertionError(f"test tried to reach the network: {address!r}")

    monkeypatch.setattr(socket.socket, "connect", guarded)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: (_ for _ in ()).throw(AssertionError("DNS lookup")))
    lc._feed_cache.clear()
    yield
    lc._feed_cache.clear()


@pytest.fixture
def downloads(monkeypatch):
    """A fake download: the blog's own address answers 403 (None), its /feed/ address gives FEED. Records each call."""
    calls: list[tuple[str, tuple]] = []
    served = {"feed": FEED}

    def fake(url, timeout=None, kinds=lc._PAGE_KINDS):
        calls.append((url, kinds))
        if url == BLOG + "/feed/" and served["feed"] is not None:
            return served["feed"], "utf-8", "https://community.fabric.microsoft.com/t5/s/rss/board?board.id=x"
        return None

    monkeypatch.setattr(lc, "_download", fake)
    return calls, served


# ---- reading an article from its blog's feed ------------------------------------------------------------------------

def test_an_article_is_read_in_full_from_its_blogs_feed(downloads):
    calls, _ = downloads
    page = read_article_from_feed(ARTICLE, BLOG)
    assert page is not None
    assert page.url == ARTICLE
    assert page.title == "Use Google BigQuery data with Power BI through Microsoft Fabric"
    assert page.text.startswith("What is new in mirroring\nMirroring for Google BigQuery copies your BigQuery tables")
    assert "Step 11 explains the setup." in page.text
    assert "<p>" not in page.text
    # the blog's usual feed addresses in the Research Agent's order, asking for a feed, not a page
    assert calls == [(BLOG + "/", lc._FEED_KINDS), (BLOG + "/feed/", lc._FEED_KINDS)]


def test_the_feed_text_is_cut_like_a_page(downloads):
    _, served = downloads
    served["feed"] = _rss((ARTICLE, "Long", "".join(f"<p>{PARAGRAPH}Part {i}.</p>" for i in range(200))))
    page = read_article_from_feed(ARTICLE, BLOG)
    assert page is not None
    assert len(page.text) <= lc._MAX_EXCERPT_CHARS
    assert page.text.endswith(".")


@pytest.mark.parametrize("link", [
    ARTICLE + "/",
    ARTICLE.replace("https://community.", "https://www.community."),
    ARTICLE.replace("Use-Google-BigQuery", "use-google-bigquery"),
    ARTICLE + "?utm_source=rss&utm_medium=feed",
    ARTICLE + "#comments",
])
def test_the_same_article_is_found_whatever_small_differences_its_link_has(downloads, link):
    assert read_article_from_feed(link, BLOG) is not None


def test_a_teaser_is_not_the_article(downloads):
    assert read_article_from_feed(OTHER, BLOG) is None


def test_an_article_the_feed_no_longer_lists_stays_unreadable(downloads):
    assert read_article_from_feed(ARTICLE.replace("5449302", "1111111"), BLOG) is None
    assert read_article_from_feed(ARTICLE + "?page=2", BLOG) is None  # a different query is a different page


def test_full_content_is_used_when_the_summary_is_only_a_teaser(downloads):
    _, served = downloads
    served["feed"] = (
        '<?xml version="1.0"?><rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>'
        f"<item><title>Post</title><link>{ARTICLE}</link><description><![CDATA[{TEASER}]]></description>"
        f"<content:encoded><![CDATA[{FULL}]]></content:encoded></item></channel></rss>"
    ).encode("utf-8")
    page = read_article_from_feed(ARTICLE, BLOG)
    assert page is not None and "Step 11 explains the setup." in page.text


def test_a_feed_is_downloaded_once_for_several_articles_and_a_failed_one_is_tried_again(downloads):
    calls, served = downloads
    read_article_from_feed(ARTICLE, BLOG)
    read_article_from_feed(OTHER, BLOG)
    assert len(calls) == 2  # both articles from the one download (the blog page itself, then /feed/)

    lc._feed_cache.clear()
    served["feed"] = None
    assert read_article_from_feed(ARTICLE, BLOG) is None
    served["feed"] = FEED
    assert read_article_from_feed(ARTICLE, BLOG) is not None  # the failure was not kept


def test_a_broken_feed_never_breaks_the_post(monkeypatch):
    monkeypatch.setattr(lc, "_download", lambda *a, **k: (b"<rss><channel><item><title>x", "utf-8", BLOG))
    assert read_article_from_feed(ARTICLE, BLOG) is None

    def boom(*a, **k):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(lc, "_download_feed", boom)
    assert read_article_from_feed(ARTICLE, BLOG) is None


# ---- when the feed is used ------------------------------------------------------------------------------------------

GIVEN = [{"source": "Fabric Updates Blog", "title": "Use Google BigQuery data with Power BI", "url": ARTICLE,
          "published": "2026-12-10", "is_primary": True, "known": ["Mirroring for Google BigQuery"],
          "feed_of": BLOG}]
FEED_PAGE = SourcePage(url=ARTICLE, title="t", text="The full article from the feed. " * 20)


def test_an_unreadable_page_is_read_from_its_blogs_feed():
    asked = []

    def from_feed(url, blog):
        asked.append((url, blog))
        return FEED_PAGE

    sources, status = read_post_sources(GIVEN, "auto", lambda url: None, from_feed)
    assert status == "used"
    assert sources[0].read and sources[0].text == FEED_PAGE.text
    assert asked == [(ARTICLE, BLOG)]


def test_the_feed_is_not_read_when_the_page_can_be_or_the_blog_is_unknown():
    def from_feed(url, blog):
        raise AssertionError("the feed should not be read")

    page = SourcePage(url=ARTICLE, title="t", text="The article page. " * 30)
    assert read_post_sources(GIVEN, "auto", lambda url: page, from_feed)[1] == "used"

    no_blog = [{k: v for k, v in GIVEN[0].items() if k != "feed_of"}]
    sources, status = read_post_sources(no_blog, "auto", lambda url: None, from_feed)
    assert status == "unreadable"
    assert sources[0].text == "Use Google BigQuery data with Power BI\nMirroring for Google BigQuery"

    assert read_post_sources(GIVEN, "never", lambda url: None, from_feed)[1] == "disabled"


def test_several_possible_blogs_are_tried_in_turn_until_one_has_the_article():
    second = "https://www.microsoft.com/en-us/microsoft-fabric/blog/"
    asked = []

    def from_feed(url, blog):
        asked.append(blog)
        return FEED_PAGE if blog == BLOG else None

    given = [{**GIVEN[0], "feed_of": [second, BLOG, "https://third.example/blog"]}]
    sources, status = read_post_sources(given, "auto", lambda url: None, from_feed)
    assert status == "used" and sources[0].text == FEED_PAGE.text
    assert asked == [second, BLOG]  # stops at the first feed that has it


def test_the_content_agent_writes_from_the_feed_text(downloads):
    from tests.test_content_one_pager import GOOD, TOPIC, _content

    llm, fake = _content([GOOD])
    topic = {**TOPIC, "source_link": ARTICLE}
    result = llm.generate_versions(**topic, sources=GIVEN, source_fetcher=lambda url: None)
    assert result[0]["source_status"] == "used"
    assert "Step 11 explains the setup." in fake.calls[0]["instructions"]
    assert "its page could not be read" not in fake.calls[0]["instructions"]


# ---- the blog an article came from ----------------------------------------------------------------------------------

FABRIC_SITE = "https://www.microsoft.com/en-us/microsoft-fabric/blog/"
UNLOGGED = "https://community.fabric.microsoft.com/t5/Fabric-Updates-Blog/Query-templates/ba-p/5462763"
VIDEO = "https://www.youtube.com/watch?v=AAAAAAAAAAA"


@pytest.fixture
def session():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, future=True)
    with contextlib.closing(factory()) as s:
        s.add_all([
            Industry(id=1, name="IT"),
            # Marketing's two Fabric blogs share a category; the fetch log says which one an article came from.
            Source(id=45, source_type="blog", category="Microsoft Fabric", url=BLOG, industry_id=1),
            Source(id=46, source_type="blog", category="Microsoft Fabric", url=FABRIC_SITE, industry_id=1),
            Source(id=32, source_type="video", category="Microsoft Fabric", url="https://www.youtube.com/@x",
                   industry_id=1),
            SourceItem(source_id=45, url=ARTICLE, title="BigQuery"),
            SourceItem(source_id=32, url=VIDEO, title="A video"),
            Topic(id=9, industry_id=1, rank=1, topic_name="BigQuery in Fabric", caption="c", short_brief="b",
                  source_type="blog", source_link=ARTICLE, score=90, is_own_topic=False),
        ])
        s.commit()
        yield s


def test_each_article_knows_the_blogs_it_may_come_from(session, monkeypatch):
    listed = [
        {"source": "Microsoft Fabric", "title": "BigQuery", "url": ARTICLE, "published": None, "is_primary": True},
        # Not in the fetch log (some runs' articles are missing from it): its category's blogs, in the order added.
        {"source": "Microsoft Fabric", "title": "Templates", "url": UNLOGGED, "published": None, "is_primary": False},
        {"source": "Microsoft Fabric", "title": "A video", "url": VIDEO, "published": None, "is_primary": False},
        {"source": "Web search: news.example", "title": "Elsewhere", "url": "https://news.example/an-article",
         "published": None, "is_primary": False},
    ]
    monkeypatch.setattr(content_router, "topic_sources", lambda s, t: (listed, []))
    out = content_router._citable_sources(session, session.get(Topic, 9))
    assert [s.get("feed_of") for s in out] == [
        [BLOG],               # the fetch log names its blog: only that one
        [BLOG, FABRIC_SITE],  # no log entry: the blogs of its category
        None,                 # the fetch log has it from a video source: no blog
        None,                 # a web search result has no blog
    ]
