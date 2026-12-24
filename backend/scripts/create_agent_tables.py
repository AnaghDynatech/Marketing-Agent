"""Creates the Assistant's tables (backend/agent; see the Agent* models at the end of app/db/models.py) in the database
named in backend/.env: agent_conversations, agent_messages, agent_runs, agent_trace_events, agent_notes and
agent_files (the files people add to their chats, 23 Dec 2026) and content_settings (the content rules people
change by talking to the Assistant, 24 Dec 2026).

Only creates the new tables: no existing table or row is changed. A table that is already there is left as it is, so
it is safe to run again.

Run with: python -m scripts.create_agent_tables
"""
from __future__ import annotations

from sqlalchemy import inspect

from app.db.models import (
    AgentConversation,
    AgentFile,
    AgentMessage,
    AgentNote,
    AgentRun,
    AgentTraceEvent,
    ContentSetting,
)
from app.db.session import engine

# In order: later tables point at earlier ones.
MODELS = (AgentConversation, AgentMessage, AgentRun, AgentTraceEvent, AgentNote, AgentFile, ContentSetting)


def main() -> None:
    existing = set(inspect(engine).get_table_names())
    for model in MODELS:
        table = model.__tablename__
        if table in existing:
            print(f"The {table} table is already there; nothing to do.")
            continue
        model.__table__.create(engine, checkfirst=True)
        print(f"Created the {table} table: {', '.join(c.name for c in model.__table__.columns)}.")


if __name__ == "__main__":
    main()
