"""Adds what posting saved videos on LinkedIn from the app needs (22 Dec 2026), and an index for the Admin's Activity
log:

1. Saves a CSV of `saved_videos` to backend/_backups/.
2. Adds an empty column `saved_videos.platform_post_id`: the LinkedIn post's ID once the app posted the video, so
   Remove from LinkedIn can delete it there again.
3. Adds a new, empty table `video_post_attempts`: each try at posting a saved video on LinkedIn (Sending, Posted,
   Rejected or Unknown), like `post_attempts` for posts. Its rows go when the saved video is deleted.
4. Adds an index on `audit_log(created_at)`, so the Activity log's newest-first pages stay quick.

No existing value changes. Safe to run twice: the second run changes nothing (besides another backup).

Run with: python -m scripts.add_linkedin_video_posting
"""
from __future__ import annotations

import csv
import datetime as dt

from sqlalchemy import text

from app.db.session import BACKEND_DIR, get_session

STATEMENTS = (
    'alter table saved_videos add column if not exists "platform_post_id" VARCHAR(200)',
    """
    create table if not exists video_post_attempts (
        id SERIAL PRIMARY KEY,
        saved_video_id INTEGER NOT NULL REFERENCES saved_videos(id) ON DELETE CASCADE,
        state VARCHAR(20) NOT NULL,
        step VARCHAR(20),
        message TEXT,
        response_code INTEGER,
        error_type VARCHAR(100),
        platform_post_id VARCHAR(200),
        video_urn VARCHAR(200),
        attempted_by_id INTEGER REFERENCES users(id),
        attempted_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    "create index if not exists ix_video_post_attempts_saved_video_id on video_post_attempts (saved_video_id)",
    "create index if not exists ix_audit_log_created_at on audit_log (created_at)",
)


def _backup(session) -> None:
    folder = BACKEND_DIR / "_backups"
    folder.mkdir(exist_ok=True)
    result = session.execute(text("select * from saved_videos order by id"))
    rows = result.fetchall()
    path = folder / f"saved_videos_before_linkedin_video_posting_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(result.keys())
        writer.writerows(rows)
    print(f"Backed up {len(rows)} rows of saved_videos to {path.name}")


def main() -> None:
    with get_session() as session:
        _backup(session)
        for statement in STATEMENTS:
            session.execute(text(statement))
    print("Ready: saved_videos.platform_post_id, table video_post_attempts, index ix_audit_log_created_at")


if __name__ == "__main__":
    main()
