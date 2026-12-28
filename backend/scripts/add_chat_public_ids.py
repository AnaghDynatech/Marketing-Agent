"""Gives every Assistant chat a random UUID for its address (28 Dec 2026), so a link shows
/assistant/3f2b8c1e-7d4a-4e09-9b56-c81f0a7d2e34 and not
/assistant/35.

1. Adds the column `public_id` to `agent_conversations`, with a rule that no two chats share one.
2. Fills it for the chats that have none. Nothing else in a chat changes, and its number stays for the database.

Safe to run twice: chats that have an id keep it. Run it before the new code starts and once more after, for a chat
started in between by the old code.

Run with: python -m scripts.add_chat_public_ids
"""
from __future__ import annotations

from sqlalchemy import text

from app.db.models import new_chat_id
from app.db.session import get_session


def main() -> None:
    with get_session() as session:
        session.execute(text("alter table agent_conversations add column if not exists public_id varchar(36)"))
        session.execute(text(
            "create unique index if not exists agent_conversations_public_id_key on agent_conversations (public_id)"
        ))
        rows = session.execute(text("select id from agent_conversations where public_id is null")).fetchall()
        if rows:
            session.execute(
                text("update agent_conversations set public_id = :public_id where id = :id"),
                [{"id": id_, "public_id": new_chat_id()} for (id_,) in rows],
            )
        total, ready = session.execute(
            text("select count(*), count(distinct public_id) from agent_conversations")
        ).one()
    print(f"Filled {len(rows)} chats; {ready} of {total} chats have their own id.")


if __name__ == "__main__":
    main()
