"""One-off migration for the review workflow (Drafting -> Awaiting approval -> Marketing approval ->
Director approval -> Ready to post -> Scheduled -> Posted).

1. Saves a CSV of the tables it touches to backend/_backups/.
2. Adds the new columns (`approval_requests.stage`, and the schedule/posted columns on `post_platforms`).
3. Moves existing posts to the stage they are really in:
   - "Awaiting approval" with no chosen version and nothing pending  -> Drafting
   - "Awaiting approval" with a pending request                       -> Marketing approval
   - "Approved" (Marketing Head had approved, no Director yet)        -> Director approval: one chosen version
     is kept per platform (the most recently chosen) and a pending `director` request is filed for it.

Safe to run twice: the second run changes nothing.

Run with: python -m scripts.migrate_review_workflow
"""
from __future__ import annotations

import csv
import datetime as dt

from sqlalchemy import text

from app.db.session import BACKEND_DIR, get_session

NEW_COLUMNS = (
    ("approval_requests", "stage", "VARCHAR(20) NOT NULL DEFAULT 'marketing'"),
    ("post_platforms", "scheduled_for", "TIMESTAMPTZ"),
    ("post_platforms", "scheduled_by_id", "INTEGER REFERENCES users(id)"),
    ("post_platforms", "posted_at", "TIMESTAMPTZ"),
    ("post_platforms", "posted_by_id", "INTEGER REFERENCES users(id)"),
    ("post_platforms", "post_url", "VARCHAR(1000)"),
    ("post_platforms", "due_notified_at", "TIMESTAMPTZ"),
)
BACKUP_TABLES = ("posts", "post_platforms", "approval_requests", "selected_content")


def _backup(session) -> None:
    folder = BACKEND_DIR / "_backups"
    folder.mkdir(exist_ok=True)
    stamp = f"{dt.datetime.now():%Y%m%d_%H%M%S}"
    for table in BACKUP_TABLES:
        result = session.execute(text(f"select * from {table} order by id"))
        rows = result.fetchall()
        path = folder / f"{table}_before_review_workflow_{stamp}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(result.keys())
            writer.writerows(rows)
        print(f"Backed up {len(rows):>3} rows of {table} to {path.name}")


def _add_columns(session) -> None:
    for table, column, ddl in NEW_COLUMNS:
        session.execute(text(f'alter table {table} add column if not exists "{column}" {ddl}'))
    print("Columns ready:", ", ".join(f"{t}.{c}" for t, c, _ in NEW_COLUMNS))


def _move_posts(session) -> None:
    moved: list[str] = []
    platforms = session.execute(
        text("select id, post_id, platform_id, status from post_platforms where status in ('Awaiting approval', 'Approved')")
    ).all()
    for pp_id, post_id, platform_id, old in platforms:
        chosen = session.execute(
            text("select id, version_number from post_versions where post_id=:p and platform_id=:pl and is_chosen"),
            {"p": post_id, "pl": platform_id},
        ).all()
        pending = session.execute(
            text("select count(*) from approval_requests where post_id=:p and platform_id=:pl and status='pending'"),
            {"p": post_id, "pl": platform_id},
        ).scalar()

        if old == "Awaiting approval":
            if pending:
                new = "Marketing approval"
            elif chosen:
                continue  # already the new meaning: chosen, waiting for the creator to submit
            else:
                new = "Drafting"
        else:  # Approved
            if not chosen:
                new = "Drafting"
            else:
                # Keep the most recently chosen version; the new flow reviews one version per platform.
                latest = session.execute(
                    text(
                        "select version_number from selected_content where post_id=:p and platform_id=:pl "
                        "and version_number = any(:vs) order by chosen_at desc limit 1"
                    ),
                    {"p": post_id, "pl": platform_id, "vs": [v[1] for v in chosen]},
                ).scalar() or max(v[1] for v in chosen)
                dropped = sorted(v[1] for v in chosen if v[1] != latest)
                session.execute(
                    text(
                        "update post_versions set is_chosen = (version_number = :keep), is_approved = false "
                        "where post_id=:p and platform_id=:pl and is_chosen"
                    ),
                    {"keep": latest, "p": post_id, "pl": platform_id},
                )
                requester = session.execute(
                    text(
                        "select requested_by_id from approval_requests where post_id=:p and platform_id=:pl "
                        "and version_number=:v and status='approved' order by id desc limit 1"
                    ),
                    {"p": post_id, "pl": platform_id, "v": latest},
                ).scalar() or session.execute(text("select owner_id from posts where id=:p"), {"p": post_id}).scalar()
                session.execute(
                    text(
                        "insert into approval_requests (post_id, platform_id, version_number, stage, status, requested_by_id) "
                        "values (:p, :pl, :v, 'director', 'pending', :u)"
                    ),
                    {"p": post_id, "pl": platform_id, "v": latest, "u": requester},
                )
                new = "Director approval"
                if dropped:
                    print(f"  post {post_id}: kept version {latest}, un-chose version(s) {dropped}")

        session.execute(text("update post_platforms set status=:s where id=:i"), {"s": new, "i": pp_id})
        session.execute(text("update posts set status=:s where id=:p"), {"s": new, "p": post_id})
        moved.append(f"post {post_id}: {old} -> {new}")
    print(f"Moved {len(moved)} post(s)" + (":" if moved else "."))
    for line in moved:
        print("  " + line)


def main() -> None:
    with get_session() as session:
        _backup(session)
        _add_columns(session)
        _move_posts(session)
        print("Statuses now:", session.execute(text("select status, count(*) from post_platforms group by 1 order by 1")).all())


if __name__ == "__main__":
    main()
