"""Creates the `videos` table the Video Agent saves into, in the database named in backend/.env.

The table keeps only: industry, YouTube id, link, title, YouTube's description, duration, channel name and upload
date (see app/db/models.py `Video`).

- No table yet: creates it.
- A table with exactly these columns: does nothing. Safe to run again.
- The older layout (the first video selection, with thumbnail, subtitles, transcript and summary columns): saves a
  CSV of every row to backend/_backups/ first, then drops the table and creates it again, empty. Its rows are not
  carried over: they were found before the 3-minute limit and the scope judge existed.

No other table is touched.

Run with: python -m scripts.create_videos_table
"""
from __future__ import annotations

import csv
import datetime as dt

from sqlalchemy import inspect, text

from app.db.models import Video
from app.db.session import BACKEND_DIR, engine, get_session


def _backup(table: str) -> None:
    with get_session() as session:
        result = session.execute(text(f"select * from {table} order by id"))
        rows = result.fetchall()
        backup_dir = BACKEND_DIR / "_backups"
        backup_dir.mkdir(exist_ok=True)
        backup = backup_dir / f"{table}_before_rebuild_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
        with backup.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(result.keys())
            writer.writerows(rows)
    print(f"Backed up {len(rows)} rows to {backup}")


def main() -> None:
    table = Video.__tablename__
    if not inspect(engine).has_table(table):
        Video.__table__.create(engine)
        print(f"Created the {table} table.")
        return

    present = {c["name"] for c in inspect(engine).get_columns(table)}
    wanted = {c.name for c in Video.__table__.columns}
    if present == wanted:
        print(f"The {table} table already has the Video Agent's columns; nothing to do.")
        return

    print(f"The {table} table has the older layout (extra: {sorted(present - wanted)}, missing: {sorted(wanted - present)}).")
    _backup(table)
    Video.__table__.drop(engine)
    Video.__table__.create(engine)
    print(f"Rebuilt the {table} table, empty, with: {', '.join(c.name for c in Video.__table__.columns)}.")


if __name__ == "__main__":
    main()
