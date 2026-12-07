"""Shared logic for bulk-importing sources from an xlsx in the Social Media
Repository format (one sheet per source type, category + url columns). Only the
links are kept; no note, file or other column is stored.

Used by both the one-off script (scripts/import_sources_from_xlsx.py) and the
POST /sources/upload API endpoint, so there is one place that understands this
file format.
"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path

import openpyxl

from app.source_links import ExtractedLink, insert_links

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


def bulk_workbook_links(wb: openpyxl.Workbook, warnings: list[str]) -> list[ExtractedLink]:
    """One link per valid (category, url) pair across the known sheets. Each sheet fixes the source type;
    the category comes from column B, carried down over empty cells. Rows with an invalid URL are skipped
    and reported in `warnings`."""
    links: list[ExtractedLink] = []
    for sheet_name, (source_type, auto_fetchable) in BULK_SHEETS.items():
        if sheet_name not in wb.sheetnames:
            continue
        current_category = ""
        for row in wb[sheet_name].iter_rows(min_row=1, values_only=True):
            cells = list(row) + [None] * (5 - len(row))
            category, url = cells[1], cells[2]

            if category and str(category).strip():
                current_category = str(category).strip()

            if not _is_valid_url(url):
                if url:
                    warnings.append(f"Skipping invalid source URL in {sheet_name!r}: {url!r}")
                continue

            links.append(
                ExtractedLink(
                    url=str(url).strip(),
                    category=current_category or sheet_name,
                    source_type=source_type,
                    auto_fetchable=auto_fetchable,
                )
            )
    return links


def import_bulk_sources(wb: openpyxl.Workbook, industry_name: str) -> tuple[int, list[str]]:
    """Adds the links of a bulk-format workbook to `sources` (skipping ones already there). Creates the
    industry if it doesn't exist yet. Returns (added_count, warnings)."""
    warnings: list[str] = []
    result = insert_links(industry_name, bulk_workbook_links(wb, warnings), default_category=None)
    return result.added, warnings
