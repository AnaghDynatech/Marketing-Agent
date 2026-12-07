"""Source management: list the current sources and add more from a file.

A source is one link with a type and a category. A file is only a way to add many links at once: it is
read, each link in it becomes its own `sources` row, and the file itself is never stored (see
app.source_links). Plain REST/JSON, no server-rendered forms or session state.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile

from app.auth import CurrentUser, get_current_user
from app.db.models import Industry
from app.db.models import Source as SourceRow
from app.db.session import get_session
from app.source_links import MAX_FILE_BYTES, UNCATEGORIZED, UnsupportedFile, extract_links, insert_links

router = APIRouter(prefix="/sources", tags=["sources"])


@router.post("/upload")
async def upload_source(
    file: UploadFile,
    industry: str = Form(...),
    current_user: CurrentUser = Depends(get_current_user),
) -> dict:
    """Reads every website, eBook or video link out of the file (xlsx, csv, docx, pdf or txt) and adds each
    as a source. Links already in the list are skipped. The file is read in memory and discarded.

    Categories come from the file (a Category column, a heading row, the sheet name, a Word heading or a
    heading line); links with none go under "Uncategorized". A spreadsheet in the Social Media Repository
    layout (sheets "Carousels and One Pagers" / "E-books" / "Videos") brings its own types as well. For
    everything else the type is worked out from the link."""
    content = await file.read(MAX_FILE_BYTES + 1)
    try:
        extraction = extract_links(file.filename or "", content)
    except UnsupportedFile as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not extraction.links:
        raise HTTPException(
            status_code=400,
            detail="No website or video links found in this file. Upload a file that lists the links.",
        )

    result = insert_links(industry, extraction.links, None)
    categories = sorted({l.category or UNCATEGORIZED for l in extraction.links})
    return {
        "found": len(extraction.links),
        "added": result.added,
        "skipped": result.skipped_existing,
        "categories": categories,
        "warnings": extraction.warnings,
    }


@router.get("")
def list_sources(industry: str) -> list[dict]:
    """Newest first. Only what the Sources table shows: type, category, link and when it was added."""
    with get_session() as session:
        industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
        if industry_row is None:
            return []
        rows = (
            session.query(SourceRow)
            .filter_by(industry_id=industry_row.id)
            .order_by(SourceRow.created_at.desc(), SourceRow.id.desc())
            .all()
        )
        return [
            {
                "id": r.id,
                "source_type": r.source_type,
                "category": r.category,
                "url": r.url,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
