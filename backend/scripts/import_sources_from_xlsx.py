"""One-time/occasional import: loads Social Media Repository.xlsx into the
`sources` table. Stands in for the architecture's "content team adds sources
on a Sources screen" until that screen exists - the same bulk-import logic is
also used by the POST /sources/upload API endpoint (see app/sources_import.py).

Run with: python -m scripts.import_sources_from_xlsx
"""
from __future__ import annotations

import logging
from pathlib import Path

from app.db.session import BACKEND_DIR
from app.sources_import import import_bulk_sources, load_workbook_from_path

logger = logging.getLogger(__name__)

DEFAULT_XLSX = BACKEND_DIR.parent / "Architecture&Source" / "Social Media Repository.xlsx"

# The real sheet only covers the Microsoft IT/D365 ecosystem today.
DEFAULT_INDUSTRY = "IT"


def import_sources(xlsx_path: Path = DEFAULT_XLSX, industry: str = DEFAULT_INDUSTRY) -> int:
    if not xlsx_path.exists():
        raise FileNotFoundError(xlsx_path)
    wb = load_workbook_from_path(xlsx_path)
    imported, warnings = import_bulk_sources(wb, industry)
    for w in warnings:
        logger.warning(w)
    return imported


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    count = import_sources()
    print(f"Imported {count} new source row(s).")
