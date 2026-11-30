"""Reads text from an uploaded source file (PDF, Word doc, plain text, or a
spreadsheet) and turns it into a single candidate. Unlike a blog/video feed,
an uploaded document is one piece of content, not a list of many items, so
this returns at most one candidate per source.
"""
from __future__ import annotations

from pathlib import Path

import openpyxl
from docx import Document
from pypdf import PdfReader

from app.storage import resolve_upload_path

from ..models import Candidate, Source
from ._http import FetchError

_MAX_EXCERPT_CHARS = 2000


def _read_pdf(path: Path) -> str:
    reader = PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _read_docx(path: Path) -> str:
    doc = Document(str(path))
    return "\n".join(p.text for p in doc.paragraphs if p.text)


def _read_txt(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _read_spreadsheet(path: Path) -> str:
    wb = openpyxl.load_workbook(path, data_only=True)
    lines = []
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            cells = [str(c) for c in row if c is not None]
            if cells:
                lines.append(" | ".join(cells))
    return "\n".join(lines)


_READERS = {
    "pdf": _read_pdf,
    "docx": _read_docx,
    "txt": _read_txt,
    "xlsx": _read_spreadsheet,
    "xls": _read_spreadsheet,
}


def fetch_file_candidate(source: Source) -> list[Candidate]:
    path = resolve_upload_path(source.url)
    if not path.exists():
        raise FetchError(f"uploaded file is missing on disk: {path}")

    extension = (source.file_extension or path.suffix.lstrip(".")).lower()
    reader = _READERS.get(extension)
    if reader is None:
        raise FetchError(f"no text reader for file type {extension!r}")

    try:
        text = reader(path)
    except Exception as exc:
        raise FetchError(f"could not read uploaded file: {exc}") from exc

    text = text.strip()
    if not text:
        raise FetchError("uploaded file has no extractable text")

    return [
        Candidate(
            title=source.original_filename or source.category,
            url=source.url,
            source_type="upload",
            source_category=source.category,
            origin_url=source.url,
            published_at=None,
            summary=text[:_MAX_EXCERPT_CHARS],
        )
    ]
