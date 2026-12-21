"""Adds the schedule columns to `saved_videos` (21 Dec 2026): once the Director approved a saved video's caption,
anyone can schedule it like an approved post, and the app reminds whoever scheduled and saved it when the time
arrives (app/scheduler.py).

1. Saves a CSV of `saved_videos` to backend/_backups/.
2. Adds three empty columns: `scheduled_for`, `scheduled_by_id` and `due_notified_at`. No existing value changes.

Safe to run twice: the second run changes nothing (besides another backup).

Run with: python -m scripts.add_video_schedule_columns
"""
from __future__ import annotations

import csv
import datetime as dt

from sqlalchemy import text

from app.db.session import BACKEND_DIR, get_session

NEW_COLUMNS = (
    ("scheduled_for", "TIMESTAMPTZ"),
    ("scheduled_by_id", "INTEGER REFERENCES users(id)"),
    ("due_notified_at", "TIMESTAMPTZ"),
)


def _backup(session) -> None:
    folder = BACKEND_DIR / "_backups"
    folder.mkdir(exist_ok=True)
    result = session.execute(text("select * from saved_videos order by id"))
    rows = result.fetchall()
    path = folder / f"saved_videos_before_schedule_columns_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(result.keys())
        writer.writerows(rows)
    print(f"Backed up {len(rows)} rows of saved_videos to {path.name}")


def main() -> None:
    with get_session() as session:
        _backup(session)
        for column, ddl in NEW_COLUMNS:
            session.execute(text(f'alter table saved_videos add column if not exists "{column}" {ddl}'))
    print("Columns ready:", ", ".join(f"saved_videos.{c}" for c, _ in NEW_COLUMNS))


if __name__ == "__main__":
    main()
