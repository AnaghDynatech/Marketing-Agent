"""Creates the `video_reviews` table (the review steps of saved videos' LinkedIn captions; see app/db/models.py
`VideoReview` and app/video_reviews.py) in the database named in backend/.env.

Only creates the new table: no existing table or row is changed. Does nothing when the table is already there, so it
is safe to run again.

Run with: python -m scripts.create_video_reviews_table
"""
from __future__ import annotations

from sqlalchemy import inspect

from app.db.models import VideoReview
from app.db.session import engine


def main() -> None:
    table = VideoReview.__tablename__
    if inspect(engine).has_table(table):
        print(f"The {table} table is already there; nothing to do.")
        return
    VideoReview.__table__.create(engine, checkfirst=True)
    print(f"Created the {table} table: {', '.join(c.name for c in VideoReview.__table__.columns)}.")


if __name__ == "__main__":
    main()
