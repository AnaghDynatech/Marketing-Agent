"""Loads the fixed research sources (blogs, e-books, videos) from Postgres.

Sources are imported from the Sources config (today: `Social Media Repository.xlsx`,
via `scripts/import_sources_from_xlsx.py`) into the `sources` table, which stands
in for the architecture's "content team adds sources on a Sources screen" until
that screen exists.
"""
from __future__ import annotations

import logging

from app.db.models import Industry
from app.db.models import Source as SourceRow
from app.db.session import get_session

from .config import ResearchConfig
from .models import Source

logger = logging.getLogger(__name__)


def load_sources(config: ResearchConfig, industry: str) -> list[Source]:
    with get_session() as session:
        industry_row = session.query(Industry).filter_by(name=industry).one_or_none()
        if industry_row is None:
            logger.warning("Unknown industry %r (not in the industries table).", industry)
            return []

        rows = session.query(SourceRow).filter_by(industry_id=industry_row.id).all()
        return [
            Source(
                source_type=row.source_type,  # type: ignore[arg-type]
                category=row.category,
                url=row.url,
                industry=industry,
                note=row.note,
                auto_fetchable=row.auto_fetchable,
                id=row.id,
                original_filename=row.original_filename,
                file_extension=row.file_extension,
            )
            for row in rows
        ]
