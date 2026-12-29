"""Brand asset management: upload any file (logo, badge, icon, font, voice
guide, anything) that the Visual Agent may later draw on, and list/delete
them. Plain REST/JSON, same shape as sources.py's upload endpoint.

The one rule every endpoint here protects: an asset's file content is never
sent to an image-generating or image-editing model call. Only its name/type/
description (plain text) ever reaches a model, to help it decide whether and
where to leave room for the asset - the actual pixels only ever get placed by
plain Pillow code (visual_agent/compositor.py), which can resize and paste
but never redraw a single one of them.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.auth import CurrentUser, get_current_user
from app.db.models import Asset, AuditLog
from app.db.session import get_session
from app.storage import resolve_asset_path, save_asset_file
from visual_agent.asset_description_client import AssetDescriptionError, write_description
from visual_agent.asset_descriptions import (
    MAX_DESCRIPTION_LENGTH,
    NEEDS_WORK_BELOW,
    AssetRef,
    assess,
    refs_from,
    trim_to_limit,
)
from visual_agent.compositor import RASTER_EXTENSIONS
from visual_agent.config import load_image_prompt_config

router = APIRouter(prefix="/assets", tags=["assets"])

# Curated suggestions only - asset_type stays free text in the DB so a new
# kind of asset never needs a migration.
SUGGESTED_ASSET_TYPES = ["logo", "badge", "icon", "person", "background", "font", "voice_guide", "other"]

MIN_NAME_LENGTH = 3


def _file_extension(filename: str) -> str:
    return Path(filename).suffix.lstrip(".").lower()


def _library_refs() -> list[AssetRef]:
    with get_session() as session:
        return refs_from(session.query(Asset).order_by(Asset.created_at.desc()).all())


def _asset_dict(a: Asset) -> dict:
    extension = a.file_extension or ""
    return {
        "id": a.id,
        "name": a.name,
        "asset_type": a.asset_type,
        "description": a.description,
        "original_filename": a.original_filename,
        "file_extension": extension,
        "file_url": f"/assets/files/{a.file_link}",
        "is_auto_compositable": extension in RASTER_EXTENSIONS,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }


@router.get("/config")
def get_assets_config() -> dict:
    """What the upload UI needs: suggested type names, and the naming
    guidance it must show the user before they upload - the Visual Agent
    only ever sees an asset's name/description as plain text, so a clear
    name is what lets it be found and used automatically for the right
    posts."""
    return {
        "suggested_asset_types": SUGGESTED_ASSET_TYPES,
        "raster_extensions": sorted(RASTER_EXTENSIONS),
        "max_description_length": MAX_DESCRIPTION_LENGTH,
        "naming_guidance": (
            "Use a short, specific name the Visual Agent can recognize later - e.g. "
            "\"Microsoft Solutions Partner Badge\", not \"badge1\" or \"final_v2\". "
            "In the description, say when it should be used (e.g. \"only for posts about "
            "Microsoft partnership or certifications\") - a vague name/description means the "
            "agent will never pick it, and a name that overlaps a routine word (e.g. \"cloud\") "
            "may get picked for posts it doesn't belong on."
        ),
    }


class CheckDescriptionRequest(BaseModel):
    name: str = ""
    asset_type: str = ""
    description: str = ""


@router.post("/check-description")
def check_description(body: CheckDescriptionRequest, current_user: CurrentUser = Depends(get_current_user)) -> dict:
    """How strong a description is, and whether its name or wording collides with another asset.
    Same rules the upload enforces, so the form can show them while the user types."""
    return assess(body.name, body.description, _library_refs(), body.asset_type).to_dict()


class SuggestDescriptionRequest(BaseModel):
    name: str
    asset_type: str = ""
    filename: str | None = None
    # What the user has typed so far; the AI keeps its facts and improves it.
    draft: str | None = None


@router.post("/suggest-description")
def suggest_description(body: SuggestDescriptionRequest, current_user: CurrentUser = Depends(get_current_user)) -> dict:
    """The AI writes a usage note from the asset's name, type and file name (never the file itself),
    checked against the library: it must be strong and different from every other asset's note.
    One retry with the problems spelled out; the best attempt is returned with its assessment."""
    clean_name = (body.name or "").strip()
    if len(clean_name) < MIN_NAME_LENGTH:
        raise HTTPException(status_code=400, detail="Add a name first. The AI writes the description from it.")

    others = _library_refs()
    config = load_image_prompt_config().azure
    problems: list[str] = []
    best: tuple[str, dict] | None = None
    for _attempt in range(2):
        try:
            raw = write_description(
                config,
                name=clean_name,
                asset_type=body.asset_type,
                filename=body.filename,
                draft=body.draft,
                others=others,
                problems=problems,
            )
        except AssetDescriptionError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        text = trim_to_limit(raw)
        assessment = assess(clean_name, text, others, body.asset_type)
        if best is None or assessment.score > best[1]["score"]:
            best = (text, assessment.to_dict())
        if not assessment.blocking and assessment.score >= NEEDS_WORK_BELOW:
            break
        problems = assessment.blocking + [c.hint for c in assessment.checks if not c.passed]

    assert best is not None
    return {"description": best[0], "assessment": best[1]}


@router.post("/upload")
async def upload_asset(
    file: UploadFile,
    name: str = Form(...),
    asset_type: str = Form(...),
    description: str = Form(...),
    current_user: CurrentUser = Depends(get_current_user),
) -> dict:
    """Accepts any file type - SVG, PNG, JPG, a font, a PDF brand guide,
    anything. Stored exactly as uploaded; never transcoded, redrawn or
    otherwise altered."""
    clean_name = (name or "").strip()
    if len(clean_name) < MIN_NAME_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=f"Give this asset a real name (at least {MIN_NAME_LENGTH} characters) - "
            "see /assets/config for naming guidance.",
        )

    clean_type = (asset_type or "").strip().lower().replace(" ", "_")
    if not clean_type:
        raise HTTPException(status_code=400, detail="asset_type is required.")

    clean_description = (description or "").strip()
    if not clean_description:
        raise HTTPException(
            status_code=400,
            detail="Description is required - say when this asset should be used, "
            "see /assets/config for naming guidance.",
        )

    # Same rule the form shows live: names and descriptions must be unique across the library and
    # the description must say when to use the asset, or the agents can't tell assets apart.
    assessment = assess(clean_name, clean_description, _library_refs(), clean_type)
    if assessment.blocking:
        conflict = bool(assessment.name_conflict or assessment.duplicate_description)
        raise HTTPException(status_code=409 if conflict else 400, detail=" ".join(assessment.blocking))

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    extension = _file_extension(file.filename or "")
    stored_name = save_asset_file(file.filename or "asset", content)

    with get_session() as session:
        asset = Asset(
            name=clean_name,
            asset_type=clean_type,
            description=clean_description,
            file_link=stored_name,
            original_filename=file.filename,
            file_extension=extension or None,
            uploaded_by_id=current_user.id,
        )
        session.add(asset)
        session.flush()
        result = _asset_dict(asset)

        session.add(
            AuditLog(
                user_id=current_user.id,
                action="asset_upload",
                entity_type="asset",
                entity_id=str(asset.id),
                details={"name": clean_name, "asset_type": clean_type, "original_filename": file.filename},
            )
        )

    return result


@router.get("")
def list_assets() -> list[dict]:
    with get_session() as session:
        rows = session.query(Asset).order_by(Asset.created_at.desc()).all()
        return [_asset_dict(a) for a in rows]


@router.delete("/{asset_id}", status_code=204)
def delete_asset(asset_id: int, current_user: CurrentUser = Depends(get_current_user)) -> None:
    with get_session() as session:
        asset = session.get(Asset, asset_id)
        if asset is None:
            raise HTTPException(status_code=404, detail="Asset not found.")
        file_link = asset.file_link
        session.delete(asset)
        session.add(
            AuditLog(
                user_id=current_user.id,
                action="asset_delete",
                entity_type="asset",
                entity_id=str(asset_id),
                details={"name": asset.name, "asset_type": asset.asset_type},
            )
        )

    try:
        resolve_asset_path(file_link).unlink(missing_ok=True)
    except OSError:
        pass


@router.get("/files/{filename}")
def get_asset_file(filename: str) -> FileResponse:
    path = resolve_asset_path(filename)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Asset file not found.")
    # Every upload gets a name of its own, so a file never changes: the browser needs to read it only once.
    return FileResponse(path, headers={"Cache-Control": "private, max-age=31536000, immutable"})
