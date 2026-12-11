"""Source management: list the current sources, add one link or many from a file, edit one, and delete one.

A source is one link with a type and a category. A file is only a way to add many links at once: it is
read, each link in it becomes its own `sources` row, and the file itself is never stored (see
app.source_links). Anyone signed in can see the list; only a Marketing Head or an Admin can add, edit or
delete (SOURCE_MANAGERS). Plain REST/JSON, no server-rendered forms or session state.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile
from pydantic import BaseModel

from app.auth import CurrentUser, require_roles
from app.db.models import AuditLog, Industry, SourceItem
from app.db.models import Source as SourceRow
from app.db.session import get_session
from app.source_links import (
    MAX_FILE_BYTES,
    UNCATEGORIZED,
    UnsupportedFile,
    extract_links,
    infer_source_type,
    insert_links,
    new_source_link,
    url_key,
)

router = APIRouter(prefix="/sources", tags=["sources"])

# Who may add and delete sources. Everyone signed in can see them.
SOURCE_MANAGERS = ("marketing_head", "admin")


def _source_dict(r: SourceRow) -> dict:
    return {
        "id": r.id,
        "source_type": r.source_type,
        "category": r.category,
        "url": r.url,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


@router.post("/upload")
async def upload_source(
    file: UploadFile,
    industry: str = Form(...),
    current_user: CurrentUser = Depends(require_roles(*SOURCE_MANAGERS)),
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
    if result.added:
        with get_session() as session:
            session.add(
                AuditLog(
                    user_id=current_user.id,
                    action="import_sources",
                    entity_type="source",
                    details={"industry": industry, "file": file.filename, "added": result.added,
                             "skipped": result.skipped_existing},
                )
            )
    return {
        "found": len(extraction.links),
        "added": result.added,
        "skipped": result.skipped_existing,
        "categories": categories,
        "warnings": extraction.warnings,
    }


class NewSourceRequest(BaseModel):
    industry: str
    url: str
    source_type: str | None = None  # blog | ebook | video; left out: worked out from the link
    category: str | None = None  # left out or empty: "Uncategorized"


@router.post("")
def add_source(
    payload: NewSourceRequest,
    current_user: CurrentUser = Depends(require_roles(*SOURCE_MANAGERS)),
) -> dict:
    """Adds one link typed in by hand. 400 if it isn't a usable link, 409 if it is already in the list."""
    try:
        link = new_source_link(payload.url, payload.source_type, payload.category)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if insert_links(payload.industry, [link]).added == 0:
        raise HTTPException(status_code=409, detail="This link is already in the sources list.")

    with get_session() as session:
        industry_row = session.query(Industry).filter_by(name=payload.industry).one()
        key = url_key(link.url)
        row = next(
            r
            for r in session.query(SourceRow)
            .filter_by(industry_id=industry_row.id)
            .order_by(SourceRow.id.desc())
            if url_key(r.url) == key
        )
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="add_source",
                entity_type="source",
                entity_id=str(row.id),
                details={"url": row.url, "source_type": row.source_type, "category": row.category},
            )
        )
        return _source_dict(row)


class UpdateSourceRequest(BaseModel):
    url: str
    source_type: str | None = None  # left out: worked out from the link
    category: str | None = None  # left out or empty: "Uncategorized"


@router.patch("/{source_id}")
def update_source(
    source_id: int,
    payload: UpdateSourceRequest,
    current_user: CurrentUser = Depends(require_roles(*SOURCE_MANAGERS)),
) -> dict:
    """Changes a source's link, type or category, with the same checks as adding one. 400 if the link can't be
    a source, 404 if the source is gone, 409 if another source already has this link. A new link is read (or
    not) as the link says: LinkedIn never is. Articles already read from the old link stay in its fetch log."""
    try:
        link = new_source_link(payload.url, payload.source_type, payload.category)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    with get_session() as session:
        source = session.get(SourceRow, source_id)
        if source is None:
            raise HTTPException(status_code=404, detail="This source is no longer in the list.")
        key = url_key(link.url)
        others = session.query(SourceRow).filter(
            SourceRow.industry_id == source.industry_id, SourceRow.id != source_id
        )
        if any(url_key(r.url) == key for r in others):
            raise HTTPException(status_code=409, detail="Another source already has this link.")

        old = {"url": source.url, "source_type": source.source_type, "category": source.category}
        new = {"url": link.url, "source_type": link.source_type, "category": link.category or UNCATEGORIZED}
        if new != old:
            if new["url"] != old["url"]:
                source.auto_fetchable = infer_source_type(link.url)[1]
            source.url, source.source_type, source.category = new["url"], new["source_type"], new["category"]
            session.add(
                AuditLog(
                    user_id=current_user.id,
                    action="update_source",
                    entity_type="source",
                    entity_id=str(source_id),
                    details={"old": old, "new": new},
                )
            )
            session.flush()
        return _source_dict(source)


@router.delete("/{source_id}")
def delete_source(
    source_id: int,
    current_user: CurrentUser = Depends(require_roles(*SOURCE_MANAGERS)),
) -> dict:
    """Removes the source so the agents stop reading it, along with its fetch log (the source_items rows that
    point at it). Topics and posts already made from it stay as they are."""
    with get_session() as session:
        source = session.get(SourceRow, source_id)
        if source is None:
            raise HTTPException(status_code=404, detail="This source is no longer in the list.")
        fetched = (
            session.query(SourceItem).filter(SourceItem.source_id == source_id).delete(synchronize_session=False)
        )
        details = {"url": source.url, "source_type": source.source_type, "category": source.category,
                   "fetch_log_rows_removed": fetched}
        session.delete(source)
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="delete_source",
                entity_type="source",
                entity_id=str(source_id),
                details=details,
            )
        )
    return {"id": source_id, "deleted": True}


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
        return [_source_dict(r) for r in rows]
