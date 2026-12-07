"""One-off cleanup: the `sources` table keeps only what the Sources screen shows (type, category, link,
date added) plus what the Research Agent needs internally (industry, auto_fetchable). Files uploaded to
add sources are read for their links and discarded, so the columns that described a stored file
(`original_filename`, `file_extension`) and the free-text `note` are no longer used.

Saves a CSV of the whole table to backend/_backups/ first, then drops the columns. Safe to run twice.

Run with: python -m scripts.drop_source_file_columns
"""
from __future__ import annotations

import csv
import datetime as dt

from sqlalchemy import text

from app.db.session import BACKEND_DIR, get_session

OBSOLETE_COLUMNS = ("note", "original_filename", "file_extension")


def main() -> None:
    with get_session() as session:
        present = [
            r[0]
            for r in session.execute(
                text("select column_name from information_schema.columns where table_name = 'sources'")
            )
        ]
        to_drop = [c for c in OBSOLETE_COLUMNS if c in present]
        if not to_drop:
            print("Nothing to do: the sources table already has only the needed columns.")
            return

        result = session.execute(text("select * from sources order by id"))
        rows = result.fetchall()
        backup_dir = BACKEND_DIR / "_backups"
        backup_dir.mkdir(exist_ok=True)
        backup = backup_dir / f"sources_before_cleanup_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
        with backup.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(result.keys())
            writer.writerows(rows)
        print(f"Backed up {len(rows)} rows to {backup}")

        for column in to_drop:
            session.execute(text(f'alter table sources drop column if exists "{column}"'))
        print("Dropped columns:", ", ".join(to_drop))


if __name__ == "__main__":
    main()
