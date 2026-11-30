"""Creates all tables and seeds the reference data (industries, platforms).

Run with: python -m app.db.init_db
"""
from __future__ import annotations

from .models import Base, Industry, Platform
from .session import engine, get_session

SEED_INDUSTRIES = ["IT"]
SEED_PLATFORMS = [
    ("LinkedIn", True),
    ("Instagram", False),
    ("Facebook", False),
]


def init_db() -> None:
    Base.metadata.create_all(engine)

    with get_session() as session:
        existing_industries = {i.name for i in session.query(Industry).all()}
        for name in SEED_INDUSTRIES:
            if name not in existing_industries:
                session.add(Industry(name=name))

        existing_platforms = {p.name for p in session.query(Platform).all()}
        for name, enabled in SEED_PLATFORMS:
            if name not in existing_platforms:
                session.add(Platform(name=name, is_enabled=enabled))


if __name__ == "__main__":
    init_db()
    print("Database initialized: tables created, industries/platforms seeded.")
