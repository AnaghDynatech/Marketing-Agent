"""Orchestrates one Research Agent topic run: blog sources -> fetch -> rank -> (web search fill) -> cache.

Marketing team's rules:
- Topics are made from the blog sources (YouTube videos are used only by the Video Agent in
  backend/video_agent; eBook pages are never read).
- Only recent articles are used: the last 14 days (`max_article_age_days`, whole IST days). An article with no date
  is left out too, since its age can't be checked (this also drops the menu links read from pages without a feed).
- All the articles about the same announcement make one topic, inside Marketing's pillars and exclusions
  (improved.py).
- A topic is never made twice: the model sees the topics of the last 15 days, the newest 30 at most, each with its
  summary (topic_history.py).
- The scope judge checks every topic against Dynatech's scope (scope_judge/judge.py).
- More sources (the user's request): a web search looks for other pages that report the same announcements as the
  blog topics, and a model call checks which topic each page reports; matching pages become supporting sources
  (more_sources.py).
- When the blogs give fewer topics than asked for, a web search looks for the missing ones, with 2 or 3 pages per
  story so a web topic has several sources too (web_fill.py).

Mirrors the architecture: only one run per industry per IST day is allowed to actually research (others reuse the
Topic cache); a failed run falls back to the last good cached topics with a warning.

Every run writes a step-by-step process log (sources, articles, the model's instructions, input and raw answer, the
scope judge, the final topics, timings) to backend/research_agent_logs/, also when it returns today's cached result.
"""
from __future__ import annotations

import concurrent.futures
import contextlib
import hashlib
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text

from app import notifier
from app.db.session import engine

from . import (cache, citations, dates, file_output, improved, ls_tracing, more_sources, progress, repeat_check,
               sites, topic_history, trace, web_fill)
from .config import BACKEND_DIR, ResearchConfig
from .fetchers import fetch_blog_candidates
from .fetchers._http import FetchError
from .llm_client import LLMRankingError, ResearchLLM
from .models import Candidate, ResearchRunResult, SkippedSource, Topic
from .sources import load_sources

logger = logging.getLogger(__name__)

LOG_DIR = BACKEND_DIR / "research_agent_logs"  # one process log per run


def _utcnow() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _now() -> datetime:
    """The current time (UTC); the age rule counts back from it."""
    return datetime.now(tz=timezone.utc)


def _secs(started: float) -> str:
    return f"{time.monotonic() - started:.1f} s"


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _day(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d") if value else "no date"


def _project_path(path: Path | None) -> str | None:
    """A path as shown to people: relative to the project folder (backend/...)."""
    if path is None:
        return None
    try:
        return path.relative_to(BACKEND_DIR.parent).as_posix()
    except ValueError:
        return str(path)


def _advisory_lock_key(industry: str, ist_date: str) -> int:
    digest = hashlib.sha256(f"research:{industry.strip().lower()}:{ist_date}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


@contextlib.contextmanager
def _run_lock(config: ResearchConfig, industry: str, ist_date: str):
    """Postgres session-level advisory lock: only one process can actually
    research a given industry/day at a time; everyone else reuses the cache."""
    key = _advisory_lock_key(industry, ist_date)
    conn = engine.connect()
    try:
        acquired = conn.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": key}).scalar()
        try:
            yield bool(acquired)
        finally:
            # Also when the run fails or is stopped: the connection goes back to the pool, and would keep the lock.
            if acquired:
                conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
    finally:
        conn.close()


def _dedup_and_rank_recency(candidates: list[Candidate], limit: int) -> list[Candidate]:
    seen: dict[str, Candidate] = {}
    for c in candidates:
        seen.setdefault(c.url, c)
    ordered = sorted(
        seen.values(),
        key=lambda c: c.published_at or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    return ordered[:limit]


def _recent_only(candidates: list[Candidate], cutoff: datetime, max_age_days: int) -> list[Candidate]:
    """Marketing rule: only articles published on or after `cutoff` (the last `max_age_days` days). An article with
    no date can't be checked and is left out too: neither its feed, nor its page's metadata, nor its link gave one
    (fetchers/blog_fetcher.py)."""
    undated = [c for c in candidates if c.published_at is None]
    old = [c for c in candidates if c.published_at is not None and c.published_at < cutoff]
    kept = [c for c in candidates if c.published_at is not None and c.published_at >= cutoff]
    if undated:
        examples = ", ".join(f"'{t}'" for t in dict.fromkeys(c.title for c in undated[:40]))
        trace.log("  %s with no publish date left out (their age can't be checked): %s.",
                  _plural(len(undated), "article", "articles"), examples[:300])
    if old:
        trace.log("  %s older than %d days left out (published before %s).",
                  _plural(len(old), "article", "articles"), max_age_days, _day(cutoff))
    return kept


def topic_sources(sources: list) -> list:
    """The sources read for topics: blog sources only (Marketing team's rule). The web search fill (web_fill.py) is
    separate and runs only when these give too few topics."""
    return [s for s in sources if s.source_type == "blog"]


def _fetch_one(config: ResearchConfig, source) -> tuple[list[Candidate], SkippedSource | None]:
    try:
        items = fetch_blog_candidates(source, config.candidates_per_source, config.request_timeout_seconds)
        return items, None
    except FetchError as exc:
        logger.warning("Source unreadable (%s): %s", source.url, exc)
        return [], SkippedSource(
            url=source.url,
            category=source.category,
            source_type=source.source_type,
            reason=str(exc),
        )


def _timed_fetch(config: ResearchConfig, source) -> tuple[list[Candidate], SkippedSource | None, str]:
    started = time.monotonic()
    items, skip = _fetch_one(config, source)
    return items, skip, _secs(started)


def _fetch_all(config: ResearchConfig, sources) -> tuple[list[Candidate], list[SkippedSource]]:
    candidates: list[Candidate] = []
    skipped: list[SkippedSource] = []

    fetchable = []
    for source in sources:
        if not source.auto_fetchable:
            skipped.append(
                SkippedSource(
                    url=source.url,
                    category=source.category,
                    source_type=source.source_type,
                    reason="manual-only source (e.g. LinkedIn e-book page); not auto-fetched",
                )
            )
            trace.log("  SKIP  %s (%s): manual-only source, not read automatically", source.category, source.url)
            continue
        fetchable.append(source)

    if not fetchable:
        return candidates, skipped

    done: dict[int, tuple[list[Candidate], SkippedSource | None, str]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(fetchable))) as pool:
        futures = {pool.submit(_timed_fetch, config, s): i for i, s in enumerate(fetchable)}
        for future in concurrent.futures.as_completed(futures):
            done[futures[future]] = future.result()

    # In the sources' own order, so the same sources always give the same order (and the same log).
    for i, source in enumerate(fetchable):
        items, skip, took = done[i]
        candidates.extend(items)
        if skip:
            skipped.append(skip)
            trace.log("  FAIL  %s (%s): %s [%s]", source.category, source.url, skip.reason, took)
        else:
            newest = max((c.published_at for c in items if c.published_at), default=None)
            trace.log("  read  %s (%s): %s, newest %s [%s]", source.category, source.url,
                      _plural(len(items), "article", "articles"), _day(newest), took)

    return candidates, skipped


def _failed_result(
    config: ResearchConfig,
    industry: str,
    ist_date: str,
    reason: str,
    candidate_count: int = 0,
    skipped: list[SkippedSource] | None = None,
    topics_per_run: int = 10,
) -> ResearchRunResult:
    trace.log("")
    trace.log("FAILED: %s", reason)
    result = ResearchRunResult(
        industry=industry,
        ist_date=ist_date,
        status="failed",
        candidate_count=candidate_count,
        skipped_sources=skipped or [],
        warnings=[reason],
        topics_per_run=topics_per_run,
        generated_at_utc=_utcnow(),
    )
    last_good = cache.find_last_good_run(config, industry, ist_date)
    if last_good:
        trace.log("  The last good run is shown instead: %s, %s.", last_good.ist_date,
                  _plural(len(last_good.topics), "topic", "topics"))
        last_good.warnings = last_good.warnings + [
            f"Today's run failed ({reason}); showing last good topics from {last_good.ist_date}."
        ]
        notifier.notify(
            "research_run_failed",
            subject=f"Research run failed for {industry} ({ist_date})",
            message=f"{reason}\n\nShowing last good topics from {last_good.ist_date}.",
        )
        return last_good
    trace.log("  There is no earlier good run to show; the failed run is saved.")
    notifier.notify(
        "research_run_failed",
        subject=f"Research run failed for {industry} ({ist_date})",
        message=reason,
    )
    cache.save_run(config, result)
    file_output.save_output(result)
    return result


def _cached(result: ResearchRunResult) -> ResearchRunResult:
    trace.log("")
    trace.log("Today's saved run is returned: made %s UTC, %s, status %s. No new research was done (switch on "
              "\"Ignore today's cached results\" to research again).", result.generated_at_utc[:16].replace("T", " "),
              _plural(len(result.topics), "topic", "topics"), result.status)
    return result


def run_research(
    config: ResearchConfig,
    industry: str,
    refresh: bool = False,
    topics_per_run: int | None = None,
) -> ResearchRunResult:
    """`topics_per_run` lets the caller ask for a different count than the
    server default (e.g. a user picking 5/10/15 in the UI). A cache hit (no
    `refresh`) only reuses a prior run that asked for this same count.

    Every call writes its own process log (backend/research_agent_logs/); `result.log_file` names it."""
    requested_count = topics_per_run if topics_per_run and topics_per_run > 0 else config.topics_per_run

    with trace.run_log(LOG_DIR, trace.file_stem("research", industry)) as log_path:
        started = time.monotonic()
        trace.log("=== Research Agent run: industry %s, %s asked for, %s; started %s IST ===",
                  industry, _plural(requested_count, "topic", "topics"),
                  "today's cache ignored" if refresh else "today's saved run is reused if there is one",
                  datetime.now(tz=cache.IST).strftime("%Y-%m-%d %H:%M:%S"))
        result: ResearchRunResult | None = None
        try:
            # LangSmith (when switched on): the whole run is one trace, each step and model call inside it.
            with ls_tracing.run(
                "Research Agent run",
                inputs={"industry": industry, "topics_asked": requested_count, "ignore_todays_cache": refresh},
                metadata={"industry": industry, "topics_asked": requested_count,
                          "process_log": _project_path(log_path)},
                tags=["research-agent"],
            ) as run_span:
                if run_span.trace_id:
                    trace.log("LangSmith: this run is traced in the project '%s' (trace id %s).",
                              ls_tracing.project(), run_span.trace_id)
                result = _research(config, industry, refresh, requested_count)
                run_span.end(**_result_summary(result))
        except Exception as exc:
            trace.log("The run stopped with an unexpected error: %s: %s", type(exc).__name__, exc)
            raise
        finally:
            if result is not None:
                trace.log("")
                trace.log("=== Result: %s, %s (%s). Took %s. ===", result.status,
                          _plural(len(result.topics), "topic", "topics"),
                          "from the cache" if result.from_cache else "fresh", _secs(started))
                if result.warnings:
                    trace.log("Warnings:\n%s", trace.indent("\n".join(result.warnings)))
        result.log_file = _project_path(log_path)
        return result


def _topic_summary(topics: list[dict]) -> list[dict]:
    """Topics as a LangSmith step shows them: short, no captions (the model call inside the step has those)."""
    return [{"topic_name": t["topic_name"], "score": t["score"], "pillar": t.get("pillar"),
             "found_by": "web search" if t.get("source_type") == "web_news" else "blog source",
             "articles": len(t.get("sources") or []) or 1, "main_link": t.get("source_link")} for t in topics]


def _result_summary(result: ResearchRunResult) -> dict:
    """The run's result as its LangSmith trace shows it."""
    return {
        "status": result.status,
        "from_cache": result.from_cache,
        "topics": [{"rank": t.rank, "score": t.score, "topic_name": t.topic_name, "pillar": t.pillar,
                    "found_by": "web search" if t.source_type == "web_news" else "blog source",
                    "articles": len(t.sources or []) or 1, "needs_review": t.needs_review,
                    "main_link": t.source_link} for t in result.topics],
        "warnings": result.warnings,
        "failed_sources": [f"{s.category} ({s.url}): {s.reason}" for s in result.skipped_sources],
        "left_out_by_marketing_rules": result.excluded_items,
        "left_out_by_scope_judge": result.judged_out,
        "left_out_as_repeats": result.repeats,
    }


def _fetch_summary(sources, fetched: list[Candidate], skipped: list[SkippedSource]) -> dict:
    failed = {s.url: s.reason for s in skipped}
    per_source = {}
    for s in sources:
        if s.url in failed:
            continue
        items = [c for c in fetched if c.origin_url == s.url]
        newest = max((c.published_at for c in items if c.published_at), default=None)
        per_source[f"{s.category} ({s.url})"] = f"{_plural(len(items), 'article', 'articles')}, newest {_day(newest)}"
    return {"articles_fetched": len(fetched), "per_source": per_source,
            "failed_sources": [f"{s.category} ({s.url}): {s.reason}" for s in skipped]}


def _article(c: Candidate) -> dict:
    return {"title": c.title, "source": c.source_category, "published": _day(c.published_at), "link": c.url}


def _research(config: ResearchConfig, industry: str, refresh: bool, requested_count: int) -> ResearchRunResult:
    ist_date = cache.ist_today()
    age_days = config.max_article_age_days  # how far back articles count, in whole IST days
    trace.log("Rules: topics are made from the blog sources (YouTube and eBook sources are never used); only articles "
              "from the last %d days count; when the blogs give too few topics, a web search looks for the rest%s. "
              "All the articles about the same announcement make one topic, Marketing's pillars and exclusions; no "
              "topic repeats one made for %s in the last %d days (the newest %d); then the scope judge checks every "
              "topic; equal scores are kept. Another web search adds other pages that report the same announcements "
              "to the blog topics as supporting sources%s.",
              age_days, "" if config.web_fill else " (switched off now: RESEARCH_WEB_FILL)", industry,
              config.topic_history_days, config.topic_history_max,
              "" if config.more_sources else " (switched off now: RESEARCH_MORE_SOURCES)")

    if not refresh:
        cached = cache.load_cached_run(config, industry, ist_date, topics_per_run=requested_count)
        if cached:
            return _cached(cached)

    with _run_lock(config, industry, ist_date) as acquired:
        if not acquired:
            trace.log("Stopped: another run is researching %s today right now; nothing was done.", industry)
            return ResearchRunResult(
                industry=industry,
                ist_date=ist_date,
                status="in_progress",
                warnings=["Research is already running for this industry today; try again shortly."],
                topics_per_run=requested_count,
                generated_at_utc=_utcnow(),
            )

        # Another request may have finished the run while we waited for the lock.
        if not refresh:
            cached = cache.load_cached_run(config, industry, ist_date, topics_per_run=requested_count)
            if cached:
                return _cached(cached)

        sources = topic_sources(load_sources(config, industry))
        trace.log("")
        trace.log("STEP 1  Read %s, up to %d newest articles each (RSS feed; with no feed, the article links on the "
                  "page, each opened for its publish date; a date or summary the feed lacks is read from the article "
                  "page's metadata).", _plural(len(sources), "blog source", "blog sources"),
                  config.candidates_per_source)
        if not sources:
            return _failed_result(
                config,
                industry,
                ist_date,
                f"No blog sources set up for industry '{industry}' yet. Topics are made from the blog sources "
                "(YouTube and eBook sources are not used).",
                topics_per_run=requested_count,
            )

        progress.step("sources", f"Reading {_plural(len(sources), 'blog source', 'blog sources')}")
        step = time.monotonic()
        with ls_tracing.step("Read blog sources", "tool", sources=[f"{s.category} ({s.url})" for s in sources],
                             newest_articles_per_source=config.candidates_per_source) as span:
            fetched, skipped = _fetch_all(config, sources)
            span.end(**_fetch_summary(sources, fetched, skipped))
        trace.log("  %s fetched [%s]", _plural(len(fetched), "article", "articles"), _secs(step))
        progress.step("articles", f"Choosing from {_plural(len(fetched), 'article', 'articles')}")
        with ls_tracing.step("Choose articles", "chain", articles_fetched=len(fetched),
                             max_age_days=age_days,
                             max_articles_to_model=config.max_candidates_to_llm) as span:
            unique = _dedup_and_rank_recency(fetched, len(fetched))

            trace.log("")
            trace.log("STEP 2  Choose the articles the model reads")
            trace.log("  %d different articles (%d repeats removed).", len(unique), len(fetched) - len(unique))
            if not unique:
                return _failed_result(
                    config,
                    industry,
                    ist_date,
                    "All blog sources were unreadable this run.",
                    skipped=skipped,
                    topics_per_run=requested_count,
                )

            # Marketing rule: articles from the last `age_days` days only (no date: left out too), counted in whole
            # days in IST (on 11 Dec, 14 days back starts on 27 Nov at 00:00 IST).
            cutoff = dates.window_start(dates.ist_day(_now()), age_days)
            recent = _recent_only(unique, cutoff, age_days)
            undated = [c for c in unique if c.published_at is None]
            candidates = recent[: config.max_candidates_to_llm]
            trace.log("  %s from the last %d days%s.", _plural(len(recent), "article is", "articles are"),
                      age_days,
                      f"; the newest {len(candidates)} go on (at most {config.max_candidates_to_llm})"
                      if len(recent) > len(candidates) else "")
            cache.log_fetched_items(candidates, {s.url: s.id for s in sources if s.id is not None})

            # An article a saved topic already uses (as its main or a supporting article) never becomes a topic again.
            previously_used = cache.get_previously_used_topic_links(industry)
            used_before = sum(1 for c in candidates if c.url in previously_used)
            candidates = [c for c in candidates if c.url not in previously_used]
            if used_before:
                trace.log("  %d were used for topics on earlier runs (as a main or supporting article) and are left out.",
                          used_before)
            elif candidates:
                trace.log("  None of them was used for a topic before.")

            excluded_items: list[dict] = []
            if candidates:
                # Nothing the Marketing rules exclude reaches the model.
                candidates, excluded_items = improved.filter_items(candidates)
                trace.log("  Marketing rules, title check (free, before the model): %d left out.", len(excluded_items))
                for x in excluded_items:
                    trace.log("    OUT  %s (%s): %s", x["title"], x["source"], x["reason"])
            trace.log("  %s to the model.", _plural(len(candidates), "article goes", "articles go"))
            span.end(different_articles=len(unique), repeats_removed=len(fetched) - len(unique),
                     no_publish_date={"count": len(undated), "examples": [c.title for c in undated[:10]]},
                     older_than_max_age=len(unique) - len(recent) - len(undated), recent=len(recent),
                     cut_to_max=max(0, len(recent) - config.max_candidates_to_llm), used_before=used_before,
                     left_out_by_marketing_rules=excluded_items, to_the_model=[_article(c) for c in candidates])

        try:
            llm = ResearchLLM(config.azure, client_wrapper=ls_tracing.wrap)
        except LLMRankingError as exc:
            return _failed_result(config, industry, ist_date, f"LLM ranking failed: {exc}", len(candidates), skipped,
                                  topics_per_run=requested_count)

        more_step, web_step = 5, 6
        asked = requested_count + improved.JUDGE_SPARE_TOPICS  # spares replace the topics the scope judge leaves out
        ranked: list[dict] = []
        empty_reason = f"No article from the last {age_days} days was left to make topics from."
        # The topics already made for this industry (topic_history.py), so the model never makes one again.
        saved_history = cache.recent_topic_history(industry, config.topic_history_days)
        history = topic_history.numbered(saved_history, config.topic_history_max)
        repeats: list[dict] = []
        trace.log("")
        if candidates:
            trace.log("STEP 3  Topics: one model call writes up to %d topics (%d + %d spare, so topics the scope "
                      "judge leaves out can be replaced); the code checks the answer, and the model gets one retry if "
                      "it broke a rule.", asked, requested_count, improved.JUDGE_SPARE_TOPICS)
            _trace_history(saved_history, history, industry, config.topic_history_days, config.topic_history_max)
            progress.step("topics", f"Writing topics from {_plural(len(candidates), 'article', 'articles')}")
            step = time.monotonic()
            try:
                with ls_tracing.step("Write topics", "chain", articles=len(candidates), topics_asked=asked) as span:
                    ranked = improved.rank_topics(llm, industry, candidates, asked, history,
                                                  config.topic_history_days)
                    span.end(topics=_topic_summary(ranked))
            except LLMRankingError as exc:
                return _failed_result(config, industry, ist_date, f"LLM ranking failed: {exc}", len(candidates),
                                      skipped, topics_per_run=requested_count)
            trace.log("  %s from the model [%s]", _plural(len(ranked), "usable topic", "usable topics"), _secs(step))
            empty_reason = "LLM returned no valid topics."
            if ranked:
                ranked, repeats = _drop_repeats(llm, ranked, history)
                if not ranked:
                    empty_reason = "Every topic the model wrote repeats a topic already made."
        else:
            trace.log("STEP 3  Topics: no article is left for the model; the web search (step %d) looks for all %d.",
                      web_step, requested_count)

        # The scope judge: an extra LLM check of every topic against Dynatech's scope; out-of-scope topics go.
        judged_out: list[dict] = []
        trace.log("")
        if ranked:
            trace.log("STEP 4  Scope judge: one model call checks all %d topics against Dynatech's scope.", len(ranked))
            progress.step("scope", f"Checking {_plural(len(ranked), 'topic', 'topics')} against Dynatech's scope")
            step = time.monotonic()
            try:
                with ls_tracing.step("Scope judge", "chain", topics=[t["topic_name"] for t in ranked]) as span:
                    ranked, judged_out = improved.judge_topics(llm, ranked, candidates)
                    span.end(in_scope=[t["topic_name"] for t in ranked], left_out=judged_out)
            except LLMRankingError as exc:
                return _failed_result(
                    config, industry, ist_date, f"The scope judge failed: {exc}", len(candidates), skipped,
                    topics_per_run=requested_count,
                )
            trace.log("  %d in scope, %d left out [%s]", len(ranked), len(judged_out), _secs(step))
            if not ranked:
                empty_reason = "The scope judge found no topic inside Dynatech's scope."
        else:
            trace.log("STEP 4  Scope judge: no topic to check.")
        chosen = improved.select_top(ranked, requested_count)  # top N by score; equal scores are all kept
        spare = [t for t in ranked if t not in chosen]

        # The user's request: other pages that report the same announcements become supporting sources.
        chosen, added_links = _more_sources(config, llm, industry, chosen, candidates, {c.url for c in unique},
                                            previously_used, cutoff, more_step)

        # Marketing team's suggestion: when the blogs are short, a web search looks for the missing topics.
        web = _web_fill(config, llm, industry, requested_count, chosen, {c.url for c in unique} | added_links,
                        previously_used, cutoff, web_step, saved_history)
        found = chosen + web.topics
        # Highest score first; equal scores: blog topics before web topics, then more sources first.
        found.sort(key=lambda t: (-t["score"], t["source_type"] == "web_news", -t.get("_support", 1),
                                  t.get("_order", 0)))
        spare += web.spare
        judged_out += web.judged_out
        repeats += web.repeats
        excluded_items += web.excluded
        all_candidates = candidates + web.candidates

        if not found:
            return _failed_result(
                config, industry, ist_date,
                empty_reason + (" The web search found none either." if web.ran else ""),
                len(all_candidates), skipped, topics_per_run=requested_count,
            )

        progress.step("save", f"Saving {_plural(len(found), 'topic', 'topics')}")
        warnings = []
        short = requested_count - len(found)
        if web.topics:
            warnings.append(f"The blog sources gave {len(chosen)} good topic(s); a web search added {len(web.topics)}.")
        if short > 0:
            if web.topics:
                warnings.append(f"Still {short} short of {requested_count}: the web search found no more.")
            elif web.ran:
                warnings.append(f"The blog sources gave {len(chosen)} good topic(s), {short} short of "
                                f"{requested_count}; the web search found none to add.")
            else:
                warnings.append(f"The blog sources gave {len(chosen)} good topic(s), {short} short of "
                                f"{requested_count}.")

        found = [improved.public_fields(r) for r in found]
        topics = [Topic(rank=i + 1, industry=industry, **r) for i, r in enumerate(found)]
        status = "ok" if len(topics) >= requested_count else "partial"
        _trace_final(topics, spare, requested_count, web_step + 1)

        result = ResearchRunResult(
            industry=industry,
            ist_date=ist_date,
            status=status,
            topics=topics,
            candidate_count=len(all_candidates),
            skipped_sources=skipped,
            warnings=warnings,
            used_web_search=bool(web.topics),
            topics_per_run=requested_count,
            generated_at_utc=_utcnow(),
            excluded_items=excluded_items,
            judged_out=judged_out,
            repeats=repeats,
        )
        cache.save_run(config, result)
        out = file_output.save_output(result)
        trace.log("  Saved to the database (research_runs and topics)%s.",
                  f" and to {_project_path(out)}" if out else "")
        return result


def _more_sources(
    config: ResearchConfig,
    llm: ResearchLLM,
    industry: str,
    chosen: list[dict],
    articles: list[Candidate],
    seen_urls: set[str],
    used_links: set[str],
    cutoff: datetime,
    step_no: int,
) -> tuple[list[dict], set[str]]:
    """The user's request (more_sources.py): a web search looks for other pages that report the same announcements as
    the blog topics; the pages a model call matches to a topic are added to it as supporting sources, and the topic's
    caption and brief are written again from all its sources (`articles`: the blog articles the topics were made
    from). Returns the topics (in the same order) and the links added. Never fails the run: a problem is logged and
    the topics keep the sources they had."""
    trace.log("")
    if not chosen:
        trace.log("STEP %d  More sources: no blog topic to look for.", step_no)
        return chosen, set()
    if not config.more_sources:
        trace.log("STEP %d  More sources: switched off (RESEARCH_MORE_SOURCES).", step_no)
        return chosen, set()
    topics = more_sources.wanted(chosen)
    if not topics:
        trace.log("STEP %d  More sources: every blog topic already has %d sources.", step_no,
                  improved.MAX_ITEMS_PER_TOPIC)
        return chosen, set()
    trace.log("STEP %d  More sources: one model call with web search looks for other pages that report the same "
              "announcements as the %s; the code reads each page, and one more model call says which topic's "
              "announcement each page reports. A matching page is added to its topic as a supporting source (the "
              "main link stays), and a last model call writes the caption and brief of those topics again from all "
              "their sources, with a source for every sentence.", step_no,
              _plural(len(topics), "blog topic", "blog topics"))
    progress.step("more_sources", f"Looking for more sources for {_plural(len(topics), 'topic', 'topics')}")
    step = time.monotonic()
    with ls_tracing.step("More sources", "chain", topics=[t["topic_name"] for t in topics]) as span:
        try:
            updated, added = _more_sources_steps(config, llm, industry, topics, articles, seen_urls, used_links,
                                                 cutoff)
        except Exception as exc:  # noqa: BLE001 - an optional step: the run never loses its topics over it
            logger.warning("More sources failed: %s", exc)
            trace.log("  More sources failed: %s. The topics keep the sources they had.", exc)
            span.end(error=str(exc))
            return chosen, set()
        span.end(sources_added=added)
    by_id = {id(old): new for old, new in zip(topics, updated)}
    chosen = [by_id.get(id(t), t) for t in chosen]
    trace.log("  %s added to %s [%s]", _plural(len(added), "supporting source", "supporting sources"),
              _plural(len({x["topic"] for x in added}), "topic", "topics"), _secs(step))
    return chosen, {x["url"] for x in added}


def _more_sources_steps(
    config: ResearchConfig,
    llm: ResearchLLM,
    industry: str,
    topics: list[dict],
    articles: list[Candidate],
    seen_urls: set[str],
    used_links: set[str],
    cutoff: datetime,
) -> tuple[list[dict], list[dict]]:
    """The search, the page reads, the matcher and the rewrite (see _more_sources). Returns (the topics, the sources
    added)."""
    age_days = config.max_article_age_days
    with ls_tracing.step("Search the web (more sources)", "tool", topics=len(topics)) as span:
        found = more_sources.search(llm, industry, topics, age_days, cutoff.date())
        span.end(links=[{"title": title, "url": url} for title, url in found])
    own = {s["url"] for t in topics for s in t.get("sources") or []}
    known = seen_urls | used_links | own
    new = [(title, url) for title, url in found if url not in known]
    trace.log("  It returned %s (%d already read from a blog or used by a topic).", _plural(len(found), "link", "links"),
              len(found) - len(new))
    if not new:
        trace.log("  No new page to check; the topics keep their sources.")
        return topics, []
    with ls_tracing.step("Read web pages (more sources)", "tool", links=[url for _, url in new]) as span:
        read = web_fill.read_pages(new)
        # After redirects a page may turn out to be one already known: check again, and keep each page once.
        pages = list({p.url: p for p in read if p.url not in known}.values())
        pages = _recent_only(pages, cutoff, age_days)
        excluded: list[dict] = []
        if pages:
            pages, excluded = improved.filter_items(pages)
            for x in excluded:
                trace.log("    OUT  %s (%s): %s", x["title"], x["source"], x["reason"])
        span.end(pages_read=[_article(c) for c in read], kept=[_article(c) for c in pages],
                 left_out_by_marketing_rules=excluded)
    trace.log("  %s to the matcher.", _plural(len(pages), "page goes", "pages go"))
    if not pages:
        trace.log("  No usable page was found; the topics keep their sources.")
        return topics, []
    with ls_tracing.step("Match pages to topics", "chain", topics=[t["topic_name"] for t in topics],
                         pages=[p.title for p in pages]) as span:
        matches = more_sources.match(llm, topics, pages)
        span.end(matches=[{"page": pages[p].title, "topic": topics[t]["topic_name"], "reason": r}
                          for p, (t, r) in sorted(matches.items())])
    updated, added, not_used = more_sources.attach(topics, pages, matches)
    for x in added:
        trace.log("    ADD   %s | %s -> %s: %s", x["title"], x["url"], x["topic"], x["reason"])
    for x in not_used:
        trace.log("    SKIP  %s | %s -> %s: %s", x["title"], x["url"], x["topic"], x["reason"])
    unmatched = len(pages) - len(matches)
    if unmatched:
        trace.log("    %s no topic's announcement (see the matcher's answer above).",
                  _plural(unmatched, "page reports", "pages report"))
    return _rewrite_with_all_sources(llm, topics, updated, articles + pages), added


def _rewrite_with_all_sources(llm: ResearchLLM, before: list[dict], topics: list[dict],
                              articles: list[Candidate]) -> list[dict]:
    """The caption and brief of every topic that got a source, written again from all its sources
    (more_sources.rewrite). A problem is logged and the topics keep their first text (and their new sources)."""
    by_url = {c.url: c for c in articles}
    changed = [i for i, (old, new) in enumerate(zip(before, topics))
               if old is not new and all(s["url"] in by_url for s in new["sources"])]
    if not changed:
        return topics
    trace.log("  The caption and brief of %s are written again from all their sources (one model call).",
              _plural(len(changed), "topic", "topics"))
    try:
        with ls_tracing.step("Rewrite with all sources", "chain",
                             topics=[topics[i]["topic_name"] for i in changed]) as span:
            done = more_sources.rewrite(llm, [topics[i] for i in changed],
                                        [[by_url[s["url"]] for s in topics[i]["sources"]] for i in changed])
            span.end(topics=[{"topic": t["topic_name"], "caption": t["caption"], "short_brief": t["short_brief"]}
                             for t in done])
    except LLMRankingError as exc:
        trace.log("  The rewrite failed: %s. The topics keep their first caption and brief.", exc)
        return topics
    out = list(topics)
    for i, t in zip(changed, done):
        out[i] = t
    return out


@dataclass
class _WebFill:
    """What the web search step added: its topics (and spares), what the judge or the title check left out, and the
    pages it read."""

    ran: bool = False
    topics: list[dict] = field(default_factory=list)
    spare: list[dict] = field(default_factory=list)
    judged_out: list[dict] = field(default_factory=list)
    repeats: list[dict] = field(default_factory=list)  # topics a topic already made covers
    excluded: list[dict] = field(default_factory=list)
    candidates: list[Candidate] = field(default_factory=list)


def _web_fill(
    config: ResearchConfig,
    llm: ResearchLLM,
    industry: str,
    requested_count: int,
    chosen: list[dict],
    seen_urls: set[str],
    used_links: set[str],
    cutoff: datetime,
    step_no: int,
    saved_history: list[dict],
) -> _WebFill:
    """Marketing team's suggestion: when the blog sources give fewer topics than asked for, a web search looks for
    the missing ones (web_fill.py). The pages found go through the same rules as blog articles: the age rule, the
    used-before filter, the Marketing title check, the topic writer, the topics already made (`saved_history`, with
    this run's blog topics added) and the scope judge. Never fails the run: a problem is logged and the run keeps its
    blog topics."""
    age_days = config.max_article_age_days
    needed = requested_count - len(chosen)
    trace.log("")
    if needed <= 0:
        trace.log("STEP %d  Web search: not needed, the blogs gave %s.", step_no,
                  _plural(len(chosen), "topic", "topics"))
        return _WebFill()
    if not config.web_fill:
        trace.log("STEP %d  Web search: switched off (RESEARCH_WEB_FILL), so the run stays %d short.", step_no, needed)
        return _WebFill()
    trace.log("STEP %d  Web search: the blogs gave %s, %d short of %d. One model call with web search looks for news "
              "and articles from the last %d days; the code then reads each page for its real date.", step_no,
              _plural(len(chosen), "topic", "topics"), needed, requested_count, age_days)
    progress.step("web", f"Searching the web for {_plural(needed, 'more topic', 'more topics')}")
    with ls_tracing.step("Web search", "chain", topics_needed=needed,
                         topics_from_blogs=[t["topic_name"] for t in chosen],
                         max_age_days=age_days) as span:
        fill = _web_fill_steps(config, llm, industry, needed, chosen, seen_urls, used_links, cutoff, age_days,
                               saved_history)
        span.end(topics_added=_topic_summary(fill.topics), pages_used=[_article(c) for c in fill.candidates],
                 left_out_by_marketing_rules=fill.excluded, left_out_as_repeats=fill.repeats,
                 left_out_by_scope_judge=fill.judged_out)
    return fill


def _web_fill_steps(
    config: ResearchConfig,
    llm: ResearchLLM,
    industry: str,
    needed: int,
    chosen: list[dict],
    seen_urls: set[str],
    used_links: set[str],
    cutoff: datetime,
    age_days: int,
    saved_history: list[dict],
) -> _WebFill:
    """The web search itself (see _web_fill); each part is its own LangSmith step when tracing is on."""
    fill = _WebFill(ran=True)
    step = time.monotonic()
    # The topics already made, with the ones this run chose from the blogs first (the newest), so neither the search
    # nor the topic writer brings the same announcement back.
    today = dates.ist_day(_now())
    history = topic_history.numbered([topic_history.run_entry(t, today) for t in chosen] + list(saved_history),
                                     config.topic_history_max)
    this_run = sum(1 for e in history if e.get("this_run"))
    trace.log("  The web topics must not repeat %s: this run's %s and %s made for %s in the last %d days.",
              _plural(len(history), "topic", "topics"), _plural(this_run, "blog topic", "blog topics"),
              _plural(len(history) - this_run, "earlier topic", "earlier topics"), industry,
              config.topic_history_days)
    covered = [e["topic_name"] for e in history]
    try:
        with ls_tracing.step("Search the web", "tool", topics_needed=needed) as span:
            found = web_fill.search(llm, industry, needed, covered, age_days, cutoff.date())
            span.end(links=[{"title": title, "url": url} for title, url in found])
    except LLMRankingError as exc:
        trace.log("  The web search failed: %s. The run keeps the blog topics.", exc)
        return fill
    new = [(title, url) for title, url in found if url not in seen_urls and url not in used_links]
    trace.log("  It returned %s (%d already read from a blog or used by a topic).", _plural(len(found), "link", "links"),
              len(found) - len(new))
    with ls_tracing.step("Read web pages", "tool", links=[url for _, url in new]) as span:
        read = web_fill.read_pages(new)
        # After redirects a page may turn out to be one already known: check again, and keep each page once.
        pages = list({p.url: p for p in read if p.url not in seen_urls and p.url not in used_links}.values())
        pages = _recent_only(pages, cutoff, age_days)
        if pages:
            pages, fill.excluded = improved.filter_items(pages)
            for x in fill.excluded:
                trace.log("    OUT  %s (%s): %s", x["title"], x["source"], x["reason"])
            pages = _drop_copies(pages)
        span.end(pages_read=[_article(c) for c in read], unreadable=len(new) - len(read),
                 kept=[_article(c) for c in pages], left_out_by_marketing_rules=fill.excluded)
    trace.log("  %s to the model.", _plural(len(pages), "page goes", "pages go"))
    if not pages:
        trace.log("  No usable page was found; the run keeps the blog topics.")
        return fill
    if not any(sites.is_official(p.url) for p in pages):
        trace.log("  None of them is an official Microsoft page, and a topic's main source must be one; the run keeps "
                  "the blog topics.")
        return fill
    fill.candidates = pages
    try:
        asked = needed + improved.JUDGE_SPARE_TOPICS
        with ls_tracing.step("Write topics (web pages)", "chain", pages=len(pages), topics_asked=asked) as span:
            ranked = improved.rank_topics(llm, industry, pages, asked, history, config.topic_history_days)
            span.end(topics=_topic_summary(ranked))
        if ranked:
            ranked, fill.repeats = _drop_repeats(llm, ranked, history)
        if ranked:
            trace.log("  The scope judge checks the %s.", _plural(len(ranked), "web topic", "web topics"))
            with ls_tracing.step("Scope judge (web topics)", "chain",
                                 topics=[t["topic_name"] for t in ranked]) as span:
                ranked, fill.judged_out = improved.judge_topics(llm, ranked, pages)
                span.end(in_scope=[t["topic_name"] for t in ranked], left_out=fill.judged_out)
        fill.topics = improved.select_top(ranked, needed)
    except LLMRankingError as exc:
        trace.log("  The web topics could not be written or checked: %s. The run keeps the blog topics.", exc)
        fill.topics, fill.judged_out, fill.repeats = [], [], []
        return fill
    fill.spare = [t for t in ranked if t not in fill.topics]
    trace.log("  %s added from the web [%s]", _plural(len(fill.topics), "topic", "topics"), _secs(step))
    return fill


def _drop_copies(pages: list[Candidate]) -> list[Candidate]:
    """Leaves out a page with the same title as another (sites.py: a repost adds no fact), keeping the official
    Microsoft one, else the one the search found first. The pages keep their order."""
    kept: list[Candidate] = []
    for p in sorted(pages, key=lambda p: not sites.is_official(p.url)):  # stable: official pages first
        original = next((k for k in kept if sites.same_title(p.title, k.title)), None)
        if original:
            trace.log("    SKIP  %s: a copy of '%s' (%s), the same title", p.url, original.title, original.url)
        else:
            kept.append(p)
    return [p for p in pages if p in kept]


def _trace_history(saved: list[dict], history: list[dict], industry: str, days: int, limit: int) -> None:
    """Logs what the model is told about the topics already made (the list itself is in the model's input)."""
    by_hand = sum(1 for e in history if e.get("own_topic"))
    undated = sum(1 for e in history if not e.get("news_date"))
    trace.log("  Topics already made: the model sees %s made for %s in the last %d days (%d added by hand) and must "
              "not make any of them again.",
              _plural(len(history), "topic", "topics"), industry, days, by_hand)
    if len(saved) > len(history):
        trace.log("  %s of the last %d days not listed again: the same name or main link as a newer one%s.",
                  _plural(len(saved) - len(history), "topic", "topics"), days,
                  f", or beyond the {limit} newest" if len(history) >= limit else "")
    if undated:
        trace.log("  %s no known news date (shown with the day it was made instead).",
                  _plural(undated, "topic has", "topics have"))


def _drop_repeats(llm: ResearchLLM, topics: list[dict], history: list[dict]) -> tuple[list[dict], list[dict]]:
    """Leaves out every topic the model marked as covered by a topic already made and a second check agrees is the
    same announcement (repeat_check.py), and logs what the model said about each topic. Returns (new topics, topics
    left out)."""
    marked = [t["topic_name"] for t in topics if t.get("_repeat_of")]
    if marked:
        with ls_tracing.step("Repeat check", "chain", marked=marked):
            topics = repeat_check.check(llm, topics, history)
    kept, repeats = topic_history.split_repeats(topics, history)
    trace.log("  Topics already made: %s, %s left out.", _plural(len(kept), "new topic", "new topics"),
              _plural(len(repeats), "repeat", "repeats"))
    for x in repeats:
        trace.log("    REPEAT %s: %s", x["title"], x["reason"])
    for t in kept:
        if t.get("_history_note"):
            trace.log("    NEW    %s: %s", t["topic_name"], t["_history_note"])
    return kept, repeats


def _trace_final(topics: list[Topic], spare: list[dict], requested_count: int, step_no: int) -> None:
    if not trace.enabled():
        return
    trace.log("")
    trace.log("STEP %d  Final topics: the top %d by score (equal scores are all kept; on equal scores blog topics come "
              "first, then more sources)", step_no, requested_count)
    for t in topics:
        pillar = f"{t.pillar} | " if t.pillar else ""
        trace.log("  #%d  score %d | %s%s", t.rank, t.score, pillar, t.topic_name)
        for n, s in enumerate(t.sources, start=1):
            trace.log("        [%d] %s %s | %s | %s | %s", n, "main" if s.get("is_primary") else "also",
                      s.get("published") or "no date", s.get("source"), s.get("title"), s.get("url"))
        for line in citations.lines(t.citations, t.sources):
            trace.log("        %s", line)
        if t.needs_review:
            trace.log("        needs review: %s", t.review_reason)
    for t in spare:
        trace.log("  not needed (score %d, beyond the top %d): %s", t["score"], requested_count, t["topic_name"])
