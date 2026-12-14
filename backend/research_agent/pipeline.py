"""Orchestrates one Research Agent topic run: blog sources -> fetch -> rank -> (web search fill) -> cache.

Marketing team's rules, in both versions:
- Topics are made from the blog sources (YouTube videos and Shorts are used only by the Video Agent in
  backend/video_agent; eBook pages are never read).
- Only recent articles are used: the last 15 days (`max_article_age_days`) in the current version, the last 14 days
  (`minor_window_days`, whole IST days) in the improved one. An article with no date is left out too, since its age
  can't be checked (this also drops the menu links read from pages without a feed).
- When the blogs give fewer topics than asked for, a web search looks for the missing ones (web_fill.py).
The improved version also never makes a topic that a topic of the last 30 days already covers (topic_history.py),
labels every topic a major or minor update and keeps a major update only for 7 days (update_rules.py), and passes its
topics through the scope judge (scope_judge/judge.py).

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
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import text

from app import notifier
from app.db.session import engine

from . import cache, file_output, improved, ls_tracing, topic_history, trace, update_rules, web_fill
from .config import BACKEND_DIR, ResearchConfig
from .fetchers import fetch_blog_candidates
from .fetchers._http import FetchError
from .llm_client import LLMRankingError, ResearchLLM
from .models import Candidate, ResearchRunResult, SkippedSource, Topic
from .sources import load_sources

logger = logging.getLogger(__name__)

LOG_DIR = BACKEND_DIR / "research_agent_logs"  # one process log per run
VERSION_NAMES = {"classic": "current", "improved": "improved"}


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
        yield bool(acquired)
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


def source_entry(candidate: Candidate) -> dict:
    """How a topic's source is recorded (and shown in the Topics popup): source name, item title, link, date."""
    return {
        "source": candidate.source_category,
        "title": candidate.title,
        "url": candidate.url,
        "published": candidate.published_at.date().isoformat() if candidate.published_at else None,
        "is_primary": True,
    }


def _with_single_source(topic: dict, candidates_by_url: dict[str, Candidate]) -> dict:
    """A current-version topic rests on one blog article: record it like the improved version does."""
    if topic.get("sources"):
        return topic
    candidate = candidates_by_url.get(topic.get("source_link") or "")
    return {**topic, "sources": [source_entry(candidate)] if candidate is not None else []}


def topic_sources(sources: list) -> list:
    """The sources read for topics: blog sources only (Marketing team's rule, both versions). The web search fill
    (web_fill.py) is separate and runs only when these give too few topics."""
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
    mode: str = "classic",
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
        mode=mode,
    )
    last_good = cache.find_last_good_run(config, industry, ist_date, mode=mode)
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
    mode: str = "classic",
) -> ResearchRunResult:
    """`topics_per_run` lets the caller ask for a different count than the
    server default (e.g. a user picking 5/10/15 in the UI). A cache hit (no
    `refresh`) only reuses a prior run that asked for this same count.

    `mode`: "classic" (the current Research Agent, unchanged) or "improved" (several sources per topic, the
    Marketing team's rules, equal scores kept; see improved.py). Each version only reuses its own cached runs.

    Every call writes its own process log (backend/research_agent_logs/); `result.log_file` names it."""
    if mode not in ("classic", "improved"):
        raise ValueError(f"Unknown research mode {mode!r}. Use classic or improved.")
    requested_count = topics_per_run if topics_per_run and topics_per_run > 0 else config.topics_per_run
    version = VERSION_NAMES[mode]

    with trace.run_log(LOG_DIR, trace.file_stem("research", industry, version)) as log_path:
        started = time.monotonic()
        trace.log("=== Research Agent run (%s version): industry %s, %s asked for, %s; started %s IST ===", version,
                  industry, _plural(requested_count, "topic", "topics"),
                  "today's cache ignored" if refresh else "today's saved run is reused if there is one",
                  datetime.now(tz=cache.IST).strftime("%Y-%m-%d %H:%M:%S"))
        result: ResearchRunResult | None = None
        try:
            # LangSmith (when switched on): the whole run is one trace, each step and model call inside it.
            with ls_tracing.run(
                "Research Agent run",
                inputs={"industry": industry, "version": version, "topics_asked": requested_count,
                        "ignore_todays_cache": refresh},
                metadata={"industry": industry, "version": version, "topics_asked": requested_count,
                          "process_log": _project_path(log_path)},
                tags=["research-agent", f"{version}-version"],
            ) as run_span:
                if run_span.trace_id:
                    trace.log("LangSmith: this run is traced in the project '%s' (trace id %s).",
                              ls_tracing.project(), run_span.trace_id)
                result = _research(config, industry, refresh, requested_count, mode)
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
             "update_type": t.get("update_type"),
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


def _research(
    config: ResearchConfig, industry: str, refresh: bool, requested_count: int, mode: str
) -> ResearchRunResult:
    is_improved = mode == "improved"
    ist_date = cache.ist_today()
    # How far back articles count: the improved version reads the minor-update window (the wider one, in whole IST
    # days); a major update must also be inside the shorter window (checked once the model has labelled it).
    age_days = config.minor_window_days if is_improved else config.max_article_age_days
    trace.log("Rules: topics are made from the blog sources (YouTube and eBook sources are never used); only articles "
              "from the last %d days count; when the blogs give too few topics, a web search looks for the rest%s. %s",
              age_days, "" if config.web_fill else " (switched off now: RESEARCH_WEB_FILL)",
              "Improved version: all the articles about the same announcement make one topic, Marketing's pillars "
              f"and exclusions; no topic repeats one made for {industry} in the last {config.topic_history_days} "
              f"days; every topic is a major or minor update (a major update counts only from the last "
              f"{config.major_window_days} days and gets +{config.major_score_boost} score; a minor one from the "
              f"last {config.minor_window_days} days); then the scope judge checks every topic; equal scores are "
              "kept." if is_improved else
              "Current version: one article per topic, picked and scored by the model.")

    if not refresh:
        cached = cache.load_cached_run(config, industry, ist_date, topics_per_run=requested_count, mode=mode)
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
            cached = cache.load_cached_run(config, industry, ist_date, topics_per_run=requested_count, mode=mode)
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
                mode=mode,
            )

        step = time.monotonic()
        with ls_tracing.step("Read blog sources", "tool", sources=[f"{s.category} ({s.url})" for s in sources],
                             newest_articles_per_source=config.candidates_per_source) as span:
            fetched, skipped = _fetch_all(config, sources)
            span.end(**_fetch_summary(sources, fetched, skipped))
        trace.log("  %s fetched [%s]", _plural(len(fetched), "article", "articles"), _secs(step))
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
                    mode=mode,
                )

            # Marketing rule: articles from the last `age_days` days only (no date: left out too). The improved
            # version counts whole days in IST (on 11 Dec, 14 days back starts on 27 Nov at 00:00 IST).
            if is_improved:
                cutoff = update_rules.window_start(update_rules.ist_day(_now()), age_days)
            else:
                cutoff = _now() - timedelta(days=age_days)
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
            if is_improved and candidates:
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
                                  topics_per_run=requested_count, mode=mode)

        web_step = 5 if is_improved else 4
        asked = requested_count + improved.JUDGE_SPARE_TOPICS if is_improved else requested_count
        ranked: list[dict] = []
        empty_reason = f"No article from the last {age_days} days was left to make topics from."
        # Improved version: the topics already made for this industry (topic_history.py), so the model never makes one
        # again and can tell a new update from one already known.
        saved_history = cache.recent_topic_history(industry, config.topic_history_days) if is_improved else None
        history = topic_history.numbered(saved_history) if saved_history is not None else None
        outside: list[dict] = []
        repeats: list[dict] = []
        trace.log("")
        if candidates:
            trace.log("STEP 3  Topics: one model call writes up to %d topics%s; the code checks the answer, and the "
                      "model gets one retry if it broke a rule.", asked,
                      f" ({requested_count} + {improved.JUDGE_SPARE_TOPICS} spare, so topics the scope judge leaves "
                      "out can be replaced)" if is_improved else "")
            if is_improved:
                _trace_history(saved_history, history, industry, config.topic_history_days)
            step = time.monotonic()
            try:
                with ls_tracing.step("Write topics", "chain", articles=len(candidates), topics_asked=asked) as span:
                    if is_improved:  # a few spare topics, so the ones the scope judge drops can be replaced
                        ranked = improved.rank_topics(llm, industry, candidates, asked, history,
                                                      config.topic_history_days)
                    else:
                        ranked = llm.rank_topics(industry, candidates, requested_count)
                    span.end(topics=_topic_summary(ranked))
            except LLMRankingError as exc:
                return _failed_result(config, industry, ist_date, f"LLM ranking failed: {exc}", len(candidates),
                                      skipped, topics_per_run=requested_count, mode=mode)
            trace.log("  %s from the model [%s]", _plural(len(ranked), "usable topic", "usable topics"), _secs(step))
            empty_reason = "LLM returned no valid topics."
            if is_improved and ranked:
                ranked, repeats = _drop_repeats(ranked, history or [])
                if not ranked:
                    empty_reason = "Every topic the model wrote repeats a topic already made."
            if is_improved and ranked:
                ranked, outside = _apply_update_windows(config, ranked)
                if not ranked:
                    empty_reason = "Every topic the model wrote was older than its update window."
        else:
            trace.log("STEP 3  Topics: no article is left for the model; the web search (step %d) looks for all %d.",
                      web_step, requested_count)

        judged_out: list[dict] = []
        if is_improved:
            # The scope judge: an extra LLM check of every topic against Dynatech's scope; out-of-scope topics go.
            trace.log("")
            if ranked:
                trace.log("STEP 4  Scope judge: one model call checks all %d topics against Dynatech's scope.",
                          len(ranked))
                step = time.monotonic()
                try:
                    with ls_tracing.step("Scope judge", "chain", topics=[t["topic_name"] for t in ranked]) as span:
                        ranked, judged_out = improved.judge_topics(llm, ranked, candidates)
                        span.end(in_scope=[t["topic_name"] for t in ranked], left_out=judged_out)
                except LLMRankingError as exc:
                    return _failed_result(
                        config, industry, ist_date, f"The scope judge failed: {exc}", len(candidates), skipped,
                        topics_per_run=requested_count, mode=mode,
                    )
                trace.log("  %d in scope, %d left out [%s]", len(ranked), len(judged_out), _secs(step))
                if not ranked:
                    empty_reason = "The scope judge found no topic inside Dynatech's scope."
            else:
                trace.log("STEP 4  Scope judge: no topic to check.")
            chosen = improved.select_top(ranked, requested_count)  # top N by score; equal scores are all kept
        else:
            ranked.sort(key=lambda r: r["score"], reverse=True)
            chosen = ranked[:requested_count]
        spare = [t for t in ranked if t not in chosen]

        # Marketing team's suggestion: when the blogs are short, a web search looks for the missing topics.
        web = _web_fill(config, llm, industry, requested_count, chosen, {c.url for c in unique}, previously_used,
                        cutoff, is_improved, web_step, saved_history)
        found = chosen + web.topics
        if is_improved:  # highest score first; equal scores: blog topics before web topics, then more sources first
            found.sort(key=lambda t: (-t["score"], t["source_type"] == "web_news", -t.get("_support", 1),
                                      t.get("_order", 0)))
        else:
            found.sort(key=lambda t: (-t["score"], t["source_type"] == "web_news"))
        spare += web.spare
        judged_out += web.judged_out
        outside += web.outside
        repeats += web.repeats
        excluded_items += web.excluded
        all_candidates = candidates + web.candidates

        if not found:
            return _failed_result(
                config, industry, ist_date,
                empty_reason + (" The web search found none either." if web.ran else ""),
                len(all_candidates), skipped, topics_per_run=requested_count, mode=mode,
            )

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

        if is_improved:
            found = [improved.public_fields(r) for r in found]
        else:
            by_url = {c.url: c for c in all_candidates}
            found = [_with_single_source(r, by_url) for r in found]
        topics = [Topic(rank=i + 1, industry=industry, **r) for i, r in enumerate(found)]
        status = "ok" if len(topics) >= requested_count else "partial"
        _trace_final(topics, spare, requested_count, is_improved, web_step + 1)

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
            mode=mode,
            excluded_items=excluded_items,
            judged_out=judged_out,
            outside_window=outside,
            repeats=repeats,
        )
        cache.save_run(config, result)
        out = file_output.save_output(result)
        trace.log("  Saved to the database (research_runs and topics)%s.",
                  f" and to {_project_path(out)}" if out else "")
        return result


@dataclass
class _WebFill:
    """What the web search step added: its topics (and spares), what the judge or the title check left out, and the
    pages it read."""

    ran: bool = False
    topics: list[dict] = field(default_factory=list)
    spare: list[dict] = field(default_factory=list)
    judged_out: list[dict] = field(default_factory=list)
    outside: list[dict] = field(default_factory=list)  # improved version: topics older than their update window
    repeats: list[dict] = field(default_factory=list)  # improved version: topics a topic already made covers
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
    is_improved: bool,
    step_no: int,
    saved_history: list[dict] | None = None,
) -> _WebFill:
    """Marketing team's suggestion: when the blog sources give fewer topics than asked for, a web search looks for
    the missing ones (web_fill.py). The pages found go through the same rules as blog articles: the age rule, the
    used-before filter, the version's own topic writer and, in the improved version, the Marketing title check, the
    topics already made (`saved_history`, with this run's blog topics added), the major/minor update windows and the
    scope judge. Never fails the run: a problem is logged and the run keeps its blog topics."""
    age_days = config.minor_window_days if is_improved else config.max_article_age_days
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
    with ls_tracing.step("Web search", "chain", topics_needed=needed,
                         topics_from_blogs=[t["topic_name"] for t in chosen],
                         max_age_days=age_days) as span:
        fill = _web_fill_steps(config, llm, industry, needed, chosen, seen_urls, used_links, cutoff, is_improved,
                               age_days, saved_history)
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
    is_improved: bool,
    age_days: int,
    saved_history: list[dict] | None = None,
) -> _WebFill:
    """The web search itself (see _web_fill); each part is its own LangSmith step when tracing is on."""
    fill = _WebFill(ran=True)
    step = time.monotonic()
    # Improved version: the topics already made, with the ones this run chose from the blogs first (the newest), so
    # neither the search nor the topic writer brings the same announcement back.
    history = None
    if saved_history is not None:
        today = update_rules.ist_day(_now())
        history = topic_history.numbered([topic_history.run_entry(t, today) for t in chosen] + list(saved_history))
        this_run = sum(1 for e in history if e.get("this_run"))
        trace.log("  The web topics must not repeat %s: this run's %s and %s made for %s in the last %d days.",
                  _plural(len(history), "topic", "topics"), _plural(this_run, "blog topic", "blog topics"),
                  _plural(len(history) - this_run, "earlier topic", "earlier topics"), industry,
                  config.topic_history_days)
    covered = [e["topic_name"] for e in history] if history is not None else [t["topic_name"] for t in chosen]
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
        if is_improved and pages:
            pages, fill.excluded = improved.filter_items(pages)
            for x in fill.excluded:
                trace.log("    OUT  %s (%s): %s", x["title"], x["source"], x["reason"])
        span.end(pages_read=[_article(c) for c in read], unreadable=len(new) - len(read),
                 kept=[_article(c) for c in pages], left_out_by_marketing_rules=fill.excluded)
    trace.log("  %s to the model.", _plural(len(pages), "page goes", "pages go"))
    if not pages:
        trace.log("  No usable page was found; the run keeps the blog topics.")
        return fill
    fill.candidates = pages
    try:
        asked = needed + improved.JUDGE_SPARE_TOPICS if is_improved else needed
        with ls_tracing.step("Write topics (web pages)", "chain", pages=len(pages), topics_asked=asked) as span:
            if is_improved:
                ranked = improved.rank_topics(llm, industry, pages, asked, history, config.topic_history_days)
            else:
                ranked = sorted(llm.rank_topics(industry, pages, needed), key=lambda r: r["score"], reverse=True)
            span.end(topics=_topic_summary(ranked))
        if is_improved:
            if ranked:
                ranked, fill.repeats = _drop_repeats(ranked, history or [])
            if ranked:
                ranked, fill.outside = _apply_update_windows(config, ranked)
            if ranked:
                trace.log("  The scope judge checks the %s.", _plural(len(ranked), "web topic", "web topics"))
                with ls_tracing.step("Scope judge (web topics)", "chain",
                                     topics=[t["topic_name"] for t in ranked]) as span:
                    ranked, fill.judged_out = improved.judge_topics(llm, ranked, pages)
                    span.end(in_scope=[t["topic_name"] for t in ranked], left_out=fill.judged_out)
            fill.topics = improved.select_top(ranked, needed)
        else:
            fill.topics = ranked[:needed]
    except LLMRankingError as exc:
        trace.log("  The web topics could not be written or checked: %s. The run keeps the blog topics.", exc)
        fill.topics, fill.judged_out, fill.outside, fill.repeats = [], [], [], []
        return fill
    fill.spare = [t for t in ranked if t not in fill.topics]
    trace.log("  %s added from the web [%s]", _plural(len(fill.topics), "topic", "topics"), _secs(step))
    return fill


def _trace_history(saved: list[dict] | None, history: list[dict] | None, industry: str, days: int) -> None:
    """Logs what the model is told about the topics already made (the list itself is in the model's input)."""
    saved, history = saved or [], history or []
    by_hand = sum(1 for e in history if e.get("own_topic"))
    undated = sum(1 for e in history if not e.get("news_date"))
    trace.log("  Topics already made: the model sees %s made for %s in the last %d days (%d added by hand) and must "
              "not make any of them again; it also uses them to label every topic a major or minor update.",
              _plural(len(history), "topic", "topics"), industry, days, by_hand)
    if len(saved) > len(history):
        trace.log("  %s of the last %d days not listed again: the same name or main link as a newer one%s.",
                  _plural(len(saved) - len(history), "topic", "topics"), days,
                  f", or beyond the {topic_history.MAX_HISTORY_TOPICS} newest" if len(history)
                  >= topic_history.MAX_HISTORY_TOPICS else "")
    if undated:
        trace.log("  %s no known news date (shown with the day it was made instead).",
                  _plural(undated, "topic has", "topics have"))


def _drop_repeats(topics: list[dict], history: list[dict]) -> tuple[list[dict], list[dict]]:
    """Improved version: leaves out every topic the model marked as covered by a topic already made, and logs what
    the model said about each topic. Returns (new topics, topics left out)."""
    kept, repeats = topic_history.split_repeats(topics, history)
    trace.log("  Topics already made: %s, %s left out.", _plural(len(kept), "new topic", "new topics"),
              _plural(len(repeats), "repeat", "repeats"))
    for x in repeats:
        trace.log("    REPEAT %s: %s", x["title"], x["reason"])
    for t in kept:
        if t.get("_history_note"):
            trace.log("    NEW    %s: %s", t["topic_name"], t["_history_note"])
    return kept, repeats


def _apply_update_windows(config: ResearchConfig, topics: list[dict]) -> tuple[list[dict], list[dict]]:
    """Improved version: keeps each topic only inside its update window (major: the last `major_window_days` days,
    minor: the last `minor_window_days`, by its first article's day), adds the major-update score boost, and logs
    every label with the model's reason. Returns (kept topics, topics left out)."""
    today = update_rules.ist_day(_now())
    kept, left_out = update_rules.apply(topics, today, config.major_window_days, config.minor_window_days,
                                        config.major_score_boost)
    majors = sum(1 for t in topics if t.get("update_type") == update_rules.MAJOR)
    trace.log("  Update windows: %d major, %d minor. A major update counts if its first article is from %s or later "
              "(the last %d days) and gets +%d score; a minor one from %s or later (the last %d days).", majors,
              len(topics) - majors, (today - timedelta(days=config.major_window_days)).isoformat(),
              config.major_window_days, config.major_score_boost,
              (today - timedelta(days=config.minor_window_days)).isoformat(), config.minor_window_days)
    for t in kept:
        boost = f", score {t['_model_score']} + {t['score'] - t['_model_score']}" if "_model_score" in t else ""
        trace.log("    %s  %s (first article %s%s): %s", t["update_type"].upper(), t["topic_name"],
                  t["_first_published"], boost, t.get("update_reason") or "no reason given")
    for x in left_out:
        trace.log("    OUT    %s: %s", x["title"], x["reason"])
    return kept, left_out


def _trace_final(topics: list[Topic], spare: list[dict], requested_count: int, is_improved: bool,
                 step_no: int) -> None:
    if not trace.enabled():
        return
    trace.log("")
    trace.log("STEP %d  Final topics: the top %d by score%s", step_no, requested_count,
              " (equal scores are all kept; on equal scores blog topics come first, then more sources)"
              if is_improved else "")
    for t in topics:
        kind = f"{t.update_type} | " if t.update_type else ""
        pillar = f"{t.pillar} | " if t.pillar else ""
        trace.log("  #%d  score %d | %s%s%s", t.rank, t.score, kind, pillar, t.topic_name)
        for s in t.sources:
            trace.log("        %s %s | %s | %s | %s", "main" if s.get("is_primary") else "also", s.get("published") or
                      "no date", s.get("source"), s.get("title"), s.get("url"))
        if t.needs_review:
            trace.log("        needs review: %s", t.review_reason)
    for t in spare:
        trace.log("  not needed (score %d, beyond the top %d): %s", t["score"], requested_count, t["topic_name"])
