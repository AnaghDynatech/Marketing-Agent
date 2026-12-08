"""Creates the `videos` table (the Research Agent's video selection: YouTube videos and Shorts with their subtitles,
transcript and summary) in the database named in backend/.env.

Adds one new, empty table and changes nothing else: no existing table, column or row is touched. Safe to run again:
when the table already exists it does nothing.

Run with: python -m scripts.create_videos_table
"""
from __future__ import annotations

from sqlalchemy import inspect

from app.db.models import Video
from app.db.session import engine


def main() -> None:
    if inspect(engine).has_table(Video.__tablename__):
        print("The videos table already exists; nothing to do.")
        return
    Video.__table__.create(engine)
    print("Created the videos table.")


if __name__ == "__main__":
    main()
