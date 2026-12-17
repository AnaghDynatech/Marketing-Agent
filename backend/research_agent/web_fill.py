"""Web search fill (Marketing team's suggestion): when the blog sources give fewer topics than asked for, the agent
looks for the missing ones on the web (news and articles).

1. One model call with the hosted web_search tool, told what Dynatech sells and the age limit. For each news story
   it is asked for 2 or 3 pages from different sites (always the official Microsoft page, which every topic needs as
   its main source, then well-known technology news sites; no reposts or aggregators), so the
   topic writer can build one topic from several sources (the user's request, 17 Dec 2026; before, it was told to
   keep one page per story, so every web topic had a single source). Only the links the search really returned (its
   URL citations) are kept, never a link the model writes in its own words. If the answer cites no page at all, its
   text goes to the log and the search is asked once more.
2. The code reads every page itself (fetchers/web_page.py) for its real title, summary and publish date. Pages on
   SKIPPED_SITES are never used (documentation is not news; one site refuses automated readers).
3. The pipeline then treats the pages like blog articles: the age rule (no date or too old: left out), the
   used-before filter, the Marketing title check, the topic writer, the topics already made (topic_history.py; the
   search is told their names too) and the scope judge.
"""
from __future__ import annotations

import concurrent.futures
import time
from datetime import date
from urllib.parse import urlparse

from scope_judge.scope import EXCLUSIONS, NOT_SOLD, pillars_text

from . import llm_client as base
from . import trace
from .fetchers.web_page import read_page
from .llm_client import ResearchLLM
from .models import Candidate

MAX_PAGES = 30  # pages read per run at most (2 or 3 pages per story)
MAX_ASKED = 12  # stories the search is asked for at most

# Sites whose pages are never used (the site and its subdomains), with the reason. The search is told to avoid them,
# and the code skips them before and after reading a page (a docs.microsoft.com link redirects to Learn).
_DOCUMENTATION = "pages are documentation, not news (their date is when the page was last edited)"
SKIPPED_SITES: dict[str, str] = {
    "learn.microsoft.com": _DOCUMENTATION,
    "docs.microsoft.com": _DOCUMENTATION,
    "community.fabric.microsoft.com": "refuses automated readers (HTTP 403); Fabric news comes from the Fabric "
                                      "blog's feed instead",
}

SEARCH_PROMPT = """You are the Research Agent of a B2B marketing system for Dynatech, a Microsoft partner that \
sells implementation and consulting services. Today is {today} (IST). The company's blog sources did not give \
enough topics for the industry "{industry}", so use the web_search tool to find recent news for this industry's \
company audience.

Find about {n} different news stories (one announcement, release or event each) that:
- were published in the last {days} days, on or after {cutoff};
- are mainly about one of these Microsoft products (Dynatech's product pillars):
{pillars}
- are not about: {never}. {not_sold}
- are not about the same announcement as these topics we already have:
{covered}

For each story, find 2 or 3 pages from different sites that report that same announcement: always its official \
Microsoft page (a page on microsoft.com: product blogs, Tech Community, Microsoft news), which is required, plus \
well-known technology news sites. A story with no official Microsoft page is not used, so leave it out. A story is \
stronger when more than one source covers it; if you find only its official page, keep the story with that page. \
Never add a page that is about a different announcement.

Every page must be one news article or announcement with its own publish date: not documentation, reference, SDK, \
training or release-notes pages, not a blog's home, category, tag or search page, and not a product or pricing \
page. Never use a page that copies another site's article (a repost), an aggregator, an event listing, a forum post, \
a tutorial or a course. Pages on these sites are never used: {skipped_sites}.

Actually call web_search; do not answer from memory. For each story write one line with its name and why it \
matters, then one line per page with its title, its site and its date, and cite that page."""


def asked_count(needed: int) -> int:
    """How many stories to ask the search for: more than needed, since some pages turn out undated, old or out of
    scope (each story has 2 or 3 pages, so one bad page rarely loses the story)."""
    return min(MAX_ASKED, max(5, needed + 3))


def search_prompt(industry: str, needed: int, covered: list[str], max_age_days: int, cutoff: date) -> str:
    never = "; ".join(EXCLUSIONS)  # as Marketing wrote them (they start with names such as "Microsoft")
    return SEARCH_PROMPT.format(
        today=base._today_ist(), industry=industry, n=asked_count(needed), days=max_age_days,
        cutoff=cutoff.isoformat(), pillars=pillars_text(), never=never, not_sold=NOT_SOLD,
        skipped_sites=", ".join(SKIPPED_SITES),
        covered="\n".join(f"  - {name}" for name in covered) or "  (none)",
    )


def skip_reason(url: str) -> str | None:
    """Why a page is never used (its site is on SKIPPED_SITES), or None."""
    host = (urlparse(url).hostname or "").lower()
    for site, reason in SKIPPED_SITES.items():
        if host == site or host.endswith("." + site):
            return f"{site} {reason}"
    return None


def search(llm: ResearchLLM, industry: str, needed: int, covered: list[str], max_age_days: int,
           cutoff: date) -> list[tuple[str, str]]:
    """(title, url) of the pages the web search really returned, at most MAX_PAGES. Raises LLMRankingError when the
    model (or its web_search tool) can't be reached."""
    instructions = search_prompt(industry, needed, covered, max_age_days, cutoff)
    if trace.once("web_search_instructions"):
        trace.log("  Search instructions to the model:\n%s", trace.indent(instructions))

    def build_kwargs(deployment: str) -> dict:
        return dict(
            model=deployment,
            instructions=instructions,
            input=f"Find about {asked_count(needed)} news stories, with 2 or 3 pages from different sites for each, "
                  f"for the industry: {industry}",
            tools=[{"type": "web_search"}],
            tool_choice="required",
        )

    found = _ask(llm, build_kwargs)
    if found:
        return found
    # Seen in real runs: the answer sometimes cites no page at all (the next run finds a dozen). Ask once more.
    trace.log("  Asking the search once more, with a note that its last answer cited no pages.")

    def build_retry_kwargs(deployment: str) -> dict:
        kwargs = build_kwargs(deployment)
        kwargs["input"] += RETRY_NOTE
        return kwargs

    return _ask(llm, build_retry_kwargs)


RETRY_NOTE = ("\n\nYour last answer cited no web pages, so none of it could be used. Call web_search now, and cite "
              "the page of every item you list.")
MAX_LOGGED_ANSWER = 1500  # characters of an answer with no links shown in the log


def _ask(llm: ResearchLLM, build_kwargs, limit: int = MAX_PAGES) -> list[tuple[str, str]]:
    """One search call: its links (at most `limit`). An answer that cites no page is written to the log, so the
    log shows why."""
    started = time.monotonic()
    response = llm._call_with_fallback(build_kwargs)
    searches = sum(1 for item in response.output if getattr(item, "type", None) == "web_search_call")
    trace.log("  The search answered in %.1f s (%s); it ran %d web %s.", time.monotonic() - started,
              trace.usage_text(response), searches, "search" if searches == 1 else "searches")
    found = base._extract_citations(response)[:limit]
    if not found:
        text = _answer_text(response)
        if len(text) > MAX_LOGGED_ANSWER:
            text = text[:MAX_LOGGED_ANSWER] + " [...]"
        trace.log("  Its answer cited no pages, so there are no links to use. What it wrote:\n%s",
                  trace.indent(text or "(no text)"))
    return found


def _answer_text(response) -> str:
    """The text the search wrote (its message parts), for the log."""
    parts = []
    for item in response.output:
        if getattr(item, "type", None) != "message":
            continue
        for part in getattr(item, "content", None) or []:
            text = getattr(part, "text", None)
            if isinstance(text, str) and text.strip():
                parts.append(text.strip())
    return "\n".join(parts)


def read_pages(found: list[tuple[str, str]]) -> list[Candidate]:
    """Reads the pages in parallel; returns the readable ones, in the search's order. A page on SKIPPED_SITES is
    never downloaded, and is dropped if a redirect led there."""
    skipped = {url: skip_reason(url) for _, url in found}
    to_read = [(i, title, url) for i, (title, url) in enumerate(found) if not skipped[url]]
    done: dict[int, Candidate | None] = {}
    if to_read:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(to_read))) as pool:
            futures = {pool.submit(read_page, url, title): i for i, title, url in to_read}
            for future in concurrent.futures.as_completed(futures):
                done[futures[future]] = future.result()
    pages = []
    for i, (title, url) in enumerate(found):
        if skipped[url]:
            trace.log("    SKIP  %s: %s", url, skipped[url])
            continue
        page = done[i]
        if page is None:
            trace.log("    SKIP  %s: the page could not be read", url)
            continue
        if skip_reason(page.url):
            trace.log("    SKIP  %s: led to %s, %s", url, page.url, skip_reason(page.url))
            continue
        trace.log("    read  %s | %s | %s", page.published_at.date().isoformat() if page.published_at else "no date",
                  page.title, page.url)
        pages.append(page)
    return pages
