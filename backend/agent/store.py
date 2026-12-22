"""The one place the Assistant's code opens database sessions (tests replace `get_session` here).

Sessions are kept short: the database may be a remote Postgres where each request takes a moment, so no session is
ever held open while the model is thinking. Read what you need into plain values inside the `with` block.
"""
from __future__ import annotations

from app.db import session as _db


def get_session():
    return _db.get_session()
