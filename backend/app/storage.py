"""Local file storage for brand assets, generated images and saved videos - stands in for the architecture's
Blob Storage until this is deployed to Azure. (Files uploaded to add sources are not stored: they
are read for their links and discarded, see app.source_links.)
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path

from app.db.session import BACKEND_DIR

ASSET_ROOT = BACKEND_DIR / "data" / "assets"
GENERATED_IMAGE_ROOT = BACKEND_DIR / "data" / "generated_images"
SAVED_VIDEO_ROOT = BACKEND_DIR / "data" / "saved_videos"  # MP4s saved from the Video Agent page

_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_filename(original_filename: str) -> str:
    name = Path(original_filename).name  # strip any path components
    return _UNSAFE_CHARS.sub("_", name) or "file"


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


def resolve_saved_video_path(relative_path: str) -> Path:
    """Resolves a `saved_videos.file_link` value back to an absolute path on disk."""
    return SAVED_VIDEO_ROOT / relative_path
