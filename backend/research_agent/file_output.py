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
    if result.judged_out:
        lines.append(f"Left out by the scope judge: {len(result.judged_out)} topic(s):")
        for x in result.judged_out:
            lines.append(f"  - {x.get('title')}: {x.get('reason')}")
    if result.outside_window:
        lines.append(f"Left out by the update windows: {len(result.outside_window)} topic(s):")
        for x in result.outside_window:
            lines.append(f"  - {x.get('title')}: {x.get('reason')}")
    if result.repeats:
        lines.append(f"Left out as repeats of topics already made: {len(result.repeats)} topic(s):")
        for x in result.repeats:
            lines.append(f"  - {x.get('title')}: {x.get('reason')}")
    lines.append("")
    for t in result.topics:
        lines.append(f"{t.rank}. {t.topic_name}  (score {t.score}, {t.source_type})")
        lines.append(f"   Caption: {t.caption}")
        lines.append(f"   Brief:   {t.short_brief}")
        lines.append(f"   Source:  {t.source_link}")
        if result.mode == "improved":
            lines.append(f"   Pillar:  {t.pillar or '-'}" + (f"   NEEDS REVIEW: {t.review_reason}" if t.needs_review else ""))
            if t.update_type:
                lines.append(f"   Update:  {t.update_type}" + (f" ({t.update_reason})" if t.update_reason else ""))
            for s in t.sources:
                lines.append(f"     {'*' if s.get('is_primary') else '-'} {s.get('source')}: {s.get('title')} <{s.get('url')}>")
        lines.append("")
    return "\n".join(lines)


def read_output(industry: str, ist_date: str, topics_per_run: int, mode: str) -> dict | None:
    """The saved JSON of a run (the latest one for that day, count and version), or None if there is none."""
    stem = f"{_slug(industry)}_{ist_date}_top{topics_per_run}" + ("_improved" if mode == "improved" else "")
    path = OUTPUT_DIR / f"{stem}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_output(result: ResearchRunResult) -> Path:
    """Writes the run's .json and .txt files; returns the .txt file's path."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    # Include the requested count so a same-day run asking for a different
    # number of topics gets its own file instead of silently overwriting one
    # with a different count (matches the DB, which keeps both runs too).
    stem = f"{_slug(result.industry)}_{result.ist_date}_top{result.topics_per_run}"
    if result.mode == "improved":  # its own file, so it never replaces the current version's file
        stem += "_improved"

    (OUTPUT_DIR / f"{stem}.json").write_text(
        json.dumps(dataclasses.asdict(result), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    txt = OUTPUT_DIR / f"{stem}.txt"
    txt.write_text(_render_txt(result), encoding="utf-8")
    return txt
