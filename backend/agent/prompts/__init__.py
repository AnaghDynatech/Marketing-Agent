"""The Assistant's prompts, kept as Markdown files next to this one (system.md, compaction.md, title.md).

Prompt caching only matches whole earlier requests, so every model request must be an exact extension of the one
before. The system prompt therefore holds only stable text (the instructions, and the summary of a long chat, which
changes rarely). The notebook, the person and today's date go in a <current_state> snapshot frozen onto the message
that started each run (agent/context.py snapshot_state), never edited afterwards.
"""
from __future__ import annotations

from datetime import datetime
from functools import cache
from pathlib import Path

from agent.llm.base import SPLIT_MARK
from app.workflow import IST

_DIR = Path(__file__).resolve().parent

STATE_OPEN = "<current_state>"
STATE_CLOSE = "</current_state>"

ROLE_NAMES = {
    "user": "User",
    "marketing_head": "Marketing Head",
    "director": "Director",
    "admin": "Admin",
}


@cache
def load(name: str) -> str:
    return (_DIR / f"{name}.md").read_text(encoding="utf-8").strip()


def system_prompt() -> str:
    return load("system")


def compaction_prompt() -> str:
    return load("compaction")


def title_prompt() -> str:
    return load("title")


def build_system_prompt(summary_block: str = "") -> str:
    """The instructions (+ the summary of the earlier part of a long chat). Nothing here changes between steps."""
    return system_prompt() + SPLIT_MARK + summary_block


def build_state_block(
    *, notebook_block: str, user_name: str, user_role: str, chat_block: str = "", files_block: str = "",
    now: datetime | None = None,
) -> str:
    now = (now or datetime.now(IST)).astimezone(IST)
    role = ROLE_NAMES.get(user_role, user_role)
    parts = [
        "Snapshot added by the app when this message was sent; not written by the person. It shows the Marketing "
        "notebook, this chat's settings and the files sent in it at that moment, and replaces earlier snapshots. "
        "Changes made after it (including your own) are reported by tool results.",
        notebook_block,
        chat_block,
        files_block,
        f"# Person\n{user_name} ({role})",
        f"# Today\n{now.strftime('%A %d %B %Y, %H:%M')} IST",
    ]
    return STATE_OPEN + "\n" + "\n\n".join(p for p in parts if p) + "\n" + STATE_CLOSE
