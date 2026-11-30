"""Shared logic for bulk-importing sources from an xlsx in the Social Media
Repository format (one sheet per source type, category + url columns).

Used by both the one-off script (scripts/import_sources_from_xlsx.py) and the
POST /sources/upload API endpoint, so there is one place that understands this
file format.
"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path

import openpyxl

from app.db.models import Industry, Source
from app.db.session import get_session

# Sheet name -> (source_type, auto_fetchable). E-books live on LinkedIn
# showcase pages, which the architecture explicitly forbids scraping, so they
# are tracked but never auto-fetched.
BULK_SHEETS: dict[str, tuple[str, bool]] = {
    "Carousels and One Pagers": ("blog", True),
    "E-books": ("ebook", False),
    "Videos": ("video", True),
}


def is_bulk_sources_workbook(wb: openpyxl.Workbook) -> bool:
    """True if this looks like the known Social Media Repository format,
    i.e. at least one of its expected sheets is present."""
    return any(name in wb.sheetnames for name in BULK_SHEETS)


def load_workbook_from_path(path: Path) -> openpyxl.Workbook:
    return openpyxl.load_workbook(path, data_only=True)


def load_workbook_from_bytes(data: bytes) -> openpyxl.Workbook:
    return openpyxl.load_workbook(BytesIO(data), data_only=True)


def _is_valid_url(value: object) -> bool:
    return isinstance(value, str) and value.strip().lower().startswith("http")


def import_bulk_sources(wb: openpyxl.Workbook, industry_name: str) -> tuple[int, list[str]]:
    """Inserts one `sources` row per valid (category, url) pair found across
    the known sheets. Creates the industry if it doesn't exist yet. Returns
    (imported_count, warnings) - warnings for rows skipped as invalid."""
    warnings: list[str] = []
    imported = 0

    with get_session() as session:
        industry = session.query(Industry).filter_by(name=industry_name).one_or_none()
        if industry is None:
            industry = Industry(name=industry_name)
            session.add(industry)
            session.flush()

        existing_urls = {
            s.url for s in session.query(Source).filter_by(industry_id=industry.id).all()
        }

        for sheet_name, (source_type, auto_fetchable) in BULK_SHEETS.items():
            if sheet_name not in wb.sheetnames:
                continue
            ws = wb[sheet_name]
            current_category = ""
            for row in ws.iter_rows(min_row=1, values_only=True):
                cells = list(row) + [None] * (5 - len(row))
                category, url, note = cells[1], cells[2], cells[3]

                if category and str(category).strip():
                    current_category = str(category).strip()

                if not _is_valid_url(url):
                    if url:
                        warnings.append(f"Skipping invalid source URL in {sheet_name!r}: {url!r}")
                    continue

                url = str(url).strip()
                if url in existing_urls:
                    continue

                session.add(
                    Source(
                        source_type=source_type,
                        category=current_category or sheet_name,
                        url=url,
                        industry_id=industry.id,
                        note=str(note).strip() if note else None,
                        auto_fetchable=auto_fetchable,
                    )
                )
                existing_urls.add(url)
                imported += 1

    return imported, warnings
