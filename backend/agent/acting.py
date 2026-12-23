"""The Assistant acting for the person whose chat it is (Phase 2).

Its action tools call the app's own functions (app/routers/content.py) with that person as the signed-in user, so
the same rights and the same records apply as on the Content page. While a tool runs:
- every audit_log row written is stamped `details.via = "assistant"` and the chat's id, so the Activity log can say
  "(by the Assistant)" without any change to the code that writes the rows;
- the token usage of the content pipeline's model calls is collected (content_agent/usage.py), so a reply's cost
  includes the posts it made.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from sqlalchemy import event

from app.auth import CurrentUser
from app.db.models import AuditLog
from content_agent import usage as usage_log

if TYPE_CHECKING:
    from agent.tools.registry import ToolContext

VIA_ASSISTANT = "assistant"

_acting: ContextVar[dict[str, Any] | None] = ContextVar("assistant_acting", default=None)


def current_user(ctx: ToolContext) -> CurrentUser:
    """The chat's owner as the app's signed-in user."""
    return CurrentUser(id=ctx.user_id, email=ctx.user_email, name=ctx.user_name, role=ctx.user_role)


@contextmanager
def acting(ctx: ToolContext) -> Iterator[list[dict[str, Any]]]:
    """Run a tool as the Assistant in this chat; yields the pipeline model calls made meanwhile (their usage)."""
    token = _acting.set({"chat_id": ctx.conversation_id})
    try:
        with usage_log.collect() as calls:
            yield calls
    finally:
        _acting.reset(token)


@event.listens_for(AuditLog, "before_insert")
def _stamp_audit_row(_mapper, _connection, row: AuditLog) -> None:
    now = _acting.get()
    if now is not None:
        row.details = {**(row.details or {}), "via": VIA_ASSISTANT, "chat_id": now["chat_id"]}
