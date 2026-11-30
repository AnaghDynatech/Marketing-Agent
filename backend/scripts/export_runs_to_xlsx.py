"""Exports research runs + their topics into an Excel workbook for easy review.

Run with: python -m scripts.export_runs_to_xlsx [--industry IT] [--out path.xlsx]
"""
from __future__ import annotations

import argparse
from pathlib import Path

import openpyxl
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from app.db.models import Industry
from app.db.models import ResearchRun as ResearchRunRow
from app.db.models import VideoTranscript as VideoTranscriptRow
from app.db.session import BACKEND_DIR, get_session

DEFAULT_OUT = BACKEND_DIR / "research_agent_output" / "research_runs_export.xlsx"

_SUMMARY_HEADERS = [
    "Run ID", "Industry", "IST Date", "Status", "Candidate Count",
    "Used Web Search", "Warnings", "Started At (UTC)", "Finished At (UTC)",
]
_TOPICS_HEADERS = [
    "IST Date", "Status", "Rank", "Topic Name", "Caption", "Short Brief",
    "Source Type", "Source Link", "Score", "Has Transcript",
    "Transcript Language", "Duration (sec)",
]


def _autosize(ws) -> None:
    for col_cells in ws.columns:
        length = max((len(str(c.value)) if c.value is not None else 0) for c in col_cells)
        col_letter = get_column_letter(col_cells[0].column)
        ws.column_dimensions[col_letter].width = min(max(length + 2, 10), 80)


def _bold_header(ws) -> None:
    for cell in ws[1]:
        cell.font = Font(bold=True)


def export(industry: str | None, out_path: Path) -> int:
    with get_session() as session:
        industries_by_id = {i.id: i.name for i in session.query(Industry).all()}

        query = session.query(ResearchRunRow)
        if industry:
            industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
            if industry_row is None:
                return 0
            query = query.filter_by(industry_id=industry_row.id)
        runs = query.order_by(ResearchRunRow.ist_date.asc()).all()

        transcripts_by_url = {vt.video_url: vt for vt in session.query(VideoTranscriptRow).all()}

        wb = openpyxl.Workbook()
        summary_ws = wb.active
        summary_ws.title = "Runs Summary"
        summary_ws.append(_SUMMARY_HEADERS)
        _bold_header(summary_ws)

        topics_ws = wb.create_sheet("Topics")
        topics_ws.append(_TOPICS_HEADERS)
        _bold_header(topics_ws)

        for run in runs:
            summary_ws.append([
                run.id,
                industries_by_id.get(run.industry_id, ""),
                run.ist_date.isoformat(),
                run.status,
                run.candidate_count,
                run.used_web_search,
                "; ".join(run.warnings or []),
                run.started_at.isoformat() if run.started_at else "",
                run.finished_at.isoformat() if run.finished_at else "",
            ])

            for topic in sorted(run.topics, key=lambda t: (t.rank is None, t.rank or 0)):
                vt = transcripts_by_url.get(topic.source_link)
                topics_ws.append([
                    run.ist_date.isoformat(),
                    run.status,
                    topic.rank,
                    topic.topic_name,
                    topic.caption,
                    topic.short_brief,
                    topic.source_type,
                    topic.source_link,
                    topic.score,
                    vt.has_transcript if vt else "",
                    vt.transcript_language if vt else "",
                    vt.duration_seconds if vt else "",
                ])

        _autosize(summary_ws)
        _autosize(topics_ws)

        out_path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(out_path)
        return len(runs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Export research runs + topics to an Excel file.")
    parser.add_argument("--industry", default=None, help="Filter to one industry, e.g. IT")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="Output .xlsx path")
    args = parser.parse_args()

    count = export(args.industry, Path(args.out))
    print(f"Exported {count} run(s) to {args.out}")
