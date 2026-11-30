"""Source management: upload a file (bulk xlsx or a single document) and list
current sources. Designed as plain REST/JSON so a future frontend can call it
directly - no server-rendered forms, no session state.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile

from app.auth import CurrentUser, get_current_user
from app.db.models import Industry
from app.db.models import Source as SourceRow
from app.db.session import get_session
from app.sources_import import import_bulk_sources, is_bulk_sources_workbook, load_workbook_from_bytes
from app.storage import save_uploaded_file

router = APIRouter(prefix="/sources", tags=["sources"])

_XLSX_EXTENSIONS = {"xlsx", "xls"}


def _file_extension(filename: str) -> str:
    return Path(filename).suffix.lstrip(".").lower()


@router.post("/upload")
async def upload_source(
    file: UploadFile,
    industry: str = Form(...),
    category: str | None = Form(None),
    note: str | None = Form(None),
    current_user: CurrentUser = Depends(get_current_user),
) -> dict:
    """Accepts any file. An xlsx matching the known bulk-sources format
    (sheets like "Carousels and One Pagers" / "E-books" / "Videos") is
    imported as many `sources` rows, one per URL found inside it. Anything
    else - a PDF, Word doc, text file, or a differently-shaped spreadsheet -
    is stored as-is and registered as a single `sources` row with
    source_type="upload", to be read directly by the Research Agent. Category
    is required for a single-file upload (it's not used for a bulk import -
    each row there gets its own category from the sheet it came from)."""
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    extension = _file_extension(file.filename or "")

    if extension in _XLSX_EXTENSIONS:
        try:
            wb = load_workbook_from_bytes(content)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not read the xlsx file: {exc}") from exc

        if is_bulk_sources_workbook(wb):
            imported, warnings = import_bulk_sources(wb, industry)
            return {
                "mode": "bulk_import",
                "imported_count": imported,
                "warnings": warnings,
            }

    clean_category = (category or "").strip()
    if not clean_category:
        raise HTTPException(status_code=400, detail="Category is required.")

    stored_path = save_uploaded_file(industry, file.filename or "upload", content)

    with get_session() as session:
        industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
        if industry_row is None:
            industry_row = Industry(name=industry)
            session.add(industry_row)
            session.flush()

        source = SourceRow(
            source_type="upload",
            category=clean_category,
            url=stored_path,
            industry_id=industry_row.id,
            note=note,
            auto_fetchable=True,
            original_filename=file.filename,
            file_extension=extension or None,
        )
        session.add(source)
        session.flush()
        source_id = source.id

    return {
        "mode": "single_file",
        "source_id": source_id,
        "original_filename": file.filename,
        "stored_path": stored_path,
    }


@router.get("")
def list_sources(industry: str) -> list[dict]:
    with get_session() as session:
        industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
        if industry_row is None:
            return []
        rows = session.query(SourceRow).filter_by(industry_id=industry_row.id).all()
        return [
            {
                "id": r.id,
                "source_type": r.source_type,
                "category": r.category,
                "url": r.url,
                "note": r.note,
                "auto_fetchable": r.auto_fetchable,
                "original_filename": r.original_filename,
                "file_extension": r.file_extension,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
