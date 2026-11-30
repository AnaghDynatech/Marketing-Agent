"""Local file storage for uploaded sources - stands in for the architecture's
Blob Storage until this is deployed to Azure (swap this module's
implementation, the `sources.url` column already just stores a path/URL
either way, so nothing upstream needs to change).
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

from app.db.session import BACKEND_DIR

UPLOAD_ROOT = BACKEND_DIR / "data" / "uploads"
ASSET_ROOT = BACKEND_DIR / "data" / "assets"
GENERATED_IMAGE_ROOT = BACKEND_DIR / "data" / "generated_images"

_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_filename(original_filename: str) -> str:
    name = Path(original_filename).name  # strip any path components
    return _UNSAFE_CHARS.sub("_", name) or "file"


def save_uploaded_file(industry: str, original_filename: str, content: bytes) -> str:
    """Saves `content` under UPLOAD_ROOT/<industry>/<uuid>_<safe name>, and
    returns the path *relative to UPLOAD_ROOT* - this relative path is what
    gets stored in `sources.url` for source_type="upload"."""
    industry_dir = UPLOAD_ROOT / _safe_filename(industry)
    industry_dir.mkdir(parents=True, exist_ok=True)

    stored_name = f"{uuid.uuid4().hex}_{_safe_filename(original_filename)}"
    (industry_dir / stored_name).write_bytes(content)

    return f"{_safe_filename(industry)}/{stored_name}"


def resolve_upload_path(relative_path: str) -> Path:
    """Resolves a `sources.url` value (for source_type="upload") back to an
    absolute path on disk."""
    return UPLOAD_ROOT / relative_path


def save_asset_file(original_filename: str, content: bytes) -> str:
    """Saves a brand asset (logo, font, etc.) under ASSET_ROOT, returns the
    path *relative to ASSET_ROOT* - stored in `assets.file_link`."""
    ASSET_ROOT.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}_{_safe_filename(original_filename)}"
    (ASSET_ROOT / stored_name).write_bytes(content)
    return stored_name


def resolve_asset_path(relative_path: str) -> Path:
    """Resolves an `assets.file_link` value back to an absolute path on disk."""
    return ASSET_ROOT / relative_path


def save_generated_image(content: bytes) -> str:
    """Saves a Visual agent-generated PNG, returns the path *relative to
    GENERATED_IMAGE_ROOT* - stored in `post_versions.image_link`."""
    GENERATED_IMAGE_ROOT.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}.png"
    (GENERATED_IMAGE_ROOT / stored_name).write_bytes(content)
    return stored_name


def resolve_generated_image_path(relative_path: str) -> Path:
    """Resolves a `post_versions.image_link` value back to an absolute path on disk."""
    return GENERATED_IMAGE_ROOT / relative_path
