"""Web search fill (Marketing team's suggestion): when the blog sources give fewer topics than asked for, the agent
looks for the missing ones on the web (news and articles).

1. One model call with the hosted web_search tool, told what Dynatech sells and the 1-month age limit. Only the
   links the search really returned (its URL citations) are kept, never a link the model writes in its own words.
2. The code reads every page itself (fetchers/web_page.py) for its real title, summary and publish date.
3. The pipeline then treats the pages like blog articles: the age rule (no date or too old: left out), the
   used-before filter, the version's own topic writer, and in the improved version the Marketing title check and
   the scope judge.
"""
from __future__ import annotations

import concurrent.futures
import time
from datetime import date

from scope_judge.scope import EXCLUSIONS, NOT_SOLD, pillars_text

from . import llm_client as base
from . import trace
from .fetchers.web_page import read_page
from .llm_client import ResearchLLM
from .models import Candidate

MAX_PAGES = 20  # pages read per run at most
MAX_ASKED = 15  # items the search is asked for at most

SEARCH_PROMPT = """You are the Research Agent of a B2B marketing system for Dynatech, a Microsoft partner that \
sells implementation and consulting services. Today is {today} (IST). The company's blog sources did not give \
enough topics for the industry "{industry}", so use the web_search tool to find recent news and articles for this \
industry's company audience.

Find about {n} different news items or articles that:
- were published in the last {days} days, on or after {cutoff};
- are mainly about one of these Microsoft products (Dynatech's product pillars):
{pillars}
- are not about: {never}. {not_sold}
- come from official Microsoft sites (product blogs, Tech Community, Learn, Microsoft news) or well-known \
technology news sites;
- are each one article or announcement page with its own publish date: not a blog's home, category, tag or \
search page, and not a product or pricing page;
- are not about the same announcement as these topics we already have:
{covered}

Actually call web_search; do not answer from memory. Skip a page that covers the same announcement as another \
page you found (keep the official one). For each item write one line with its title, its date and why it matters, \
and cite its page."""


def asked_count(needed: int) -> int:
    """How many items to ask the search for: more than needed, since some pages turn out undated, old or out of
    scope."""
    return min(MAX_ASKED, max(6, needed * 2 + 2))


def search_prompt(industry: str, needed: int, covered: list[str], max_age_days: int, cutoff: date) -> str:
    never = "; ".join(EXCLUSIONS)  # as Marketing wrote them (they start with names such as "Microsoft")
    return SEARCH_PROMPT.format(
        today=base._today_ist(), industry=industry, n=asked_count(needed), days=max_age_days,
        cutoff=cutoff.isoformat(), pillars=pillars_text(), never=never, not_sold=NOT_SOLD,
        covered="\n".join(f"  - {name}" for name in covered) or "  (none)",
    )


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
            input=f"Find about {asked_count(needed)} news items or articles for the industry: {industry}",
            tools=[{"type": "web_search"}],
            tool_choice="required",
        )

    started = time.monotonic()
    response = llm._call_with_fallback(build_kwargs)
    trace.log("  The search answered in %.1f s (%s).", time.monotonic() - started, trace.usage_text(response))
    return base._extract_citations(response)[:MAX_PAGES]


def read_pages(found: list[tuple[str, str]]) -> list[Candidate]:
    """Reads the pages in parallel; returns the readable ones, in the search's order."""
    if not found:
        return []
    done: dict[int, Candidate | None] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(found))) as pool:
        futures = {pool.submit(read_page, url, title): i for i, (title, url) in enumerate(found)}
        for future in concurrent.futures.as_completed(futures):
            done[futures[future]] = future.result()
    pages = []
    for i, (title, url) in enumerate(found):
        page = done[i]
        if page is None:
            trace.log("    SKIP  %s: the page could not be read", url)
            continue
        trace.log("    read  %s | %s | %s", page.published_at.date().isoformat() if page.published_at else "no date",
                  page.title, page.url)
        pages.append(page)
    return pages
