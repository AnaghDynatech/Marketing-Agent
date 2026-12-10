"""CLI entry point: python -m research_agent --industry IT [--refresh]"""
from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import sys

from . import ls_tracing
from .config import MAX_TOPICS_PER_RUN, MIN_TOPICS_PER_RUN, load_config
from .pipeline import run_research


def _topics_count(value: str) -> int:
    n = int(value)
    if not (MIN_TOPICS_PER_RUN <= n <= MAX_TOPICS_PER_RUN):
        raise argparse.ArgumentTypeError(
            f"--topics must be between {MIN_TOPICS_PER_RUN} and {MAX_TOPICS_PER_RUN}, got {n}"
        )
    return n


def main(argv: list[str] | None = None) -> int:
    # Windows consoles often default stdout to cp1252, which can't encode
    # characters an LLM commonly produces (smart quotes, em/en dashes, etc.).
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Run the Marketing Agent's Research Agent.")
    parser.add_argument("--industry", required=True, help="Industry to research, e.g. IT")
    parser.add_argument("--refresh", action="store_true", help="Ignore today's cache and re-research")
    parser.add_argument(
        "--topics",
        type=_topics_count,
        default=None,
        help="How many topics to generate, e.g. 5 or 10 (default: server config)",
    )
    parser.add_argument("--json", action="store_true", help="Print raw JSON instead of a table")
    parser.add_argument("-v", "--verbose", action="store_true", help="Show debug logs")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

    config = load_config()
    try:
        result = run_research(config, args.industry, refresh=args.refresh, topics_per_run=args.topics)
    finally:
        ls_tracing.flush()  # LangSmith sends traces in the background: wait for them before this process exits

    if args.json:
        print(json.dumps(dataclasses.asdict(result), indent=2, ensure_ascii=False, default=str))
        return 0 if result.status in ("ok", "partial") else 1

    print(f"\nIndustry: {result.industry}  |  IST date: {result.ist_date}  |  status: {result.status}"
          f"{'  (from cache)' if result.from_cache else ''}"
          f"{'  (used web search)' if result.used_web_search else ''}")
    for w in result.warnings:
        print(f"  ! {w}")
    if result.log_file:
        print(f"  Process log: {result.log_file}")
    if result.skipped_sources:
        print(f"  Skipped {len(result.skipped_sources)} source(s):")
        for s in result.skipped_sources:
            print(f"    - [{s.source_type}] {s.category}: {s.url} -> {s.reason}")

    print()
    for t in result.topics:
        print(f"{t.rank}. {t.topic_name}  (score {t.score}, {t.source_type})")
        print(f"   Caption: {t.caption}")
        print(f"   Brief:   {t.short_brief}")
        print(f"   Source:  {t.source_link}")
        print()

    return 0 if result.status in ("ok", "partial") else 1


if __name__ == "__main__":
    sys.exit(main())
