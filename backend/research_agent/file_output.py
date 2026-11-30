"""Writes each research run's result to disk, alongside the database save, so
results are easy to review/share without a Postgres client."""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

from .config import BACKEND_DIR
from .models import ResearchRunResult

OUTPUT_DIR = BACKEND_DIR / "research_agent_output"


def _slug(industry: str) -> str:
    return industry.strip().lower().replace(" ", "_")


def _render_txt(result: ResearchRunResult) -> str:
    lines = [
        f"Industry: {result.industry}  |  IST date: {result.ist_date}  |  status: {result.status}",
        f"Generated at (UTC): {result.generated_at_utc}",
        f"Topics requested: {result.topics_per_run}",
        f"Candidates considered: {result.candidate_count}",
        f"Web search fallback used: {result.used_web_search}",
    ]
    for w in result.warnings:
        lines.append(f"  ! {w}")
    if result.skipped_sources:
        lines.append(f"Skipped {len(result.skipped_sources)} source(s):")
        for s in result.skipped_sources:
            lines.append(f"  - [{s.source_type}] {s.category}: {s.url} -> {s.reason}")
    lines.append("")
    for t in result.topics:
        lines.append(f"{t.rank}. {t.topic_name}  (score {t.score}, {t.source_type})")
        lines.append(f"   Caption: {t.caption}")
        lines.append(f"   Brief:   {t.short_brief}")
        lines.append(f"   Source:  {t.source_link}")
        lines.append("")
    return "\n".join(lines)


def save_output(result: ResearchRunResult) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    # Include the requested count so a same-day run asking for a different
    # number of topics gets its own file instead of silently overwriting one
    # with a different count (matches the DB, which keeps both runs too).
    stem = f"{_slug(result.industry)}_{result.ist_date}_top{result.topics_per_run}"

    (OUTPUT_DIR / f"{stem}.json").write_text(
        json.dumps(dataclasses.asdict(result), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    (OUTPUT_DIR / f"{stem}.txt").write_text(_render_txt(result), encoding="utf-8")
