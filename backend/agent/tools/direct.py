"""Whether the person's own message already is the go-ahead for a run, so no "Go ahead?" card is needed."""
from __future__ import annotations

import re

from agent import store
from agent.tools.registry import ToolContext
from app.db.models import AgentMessage


def asked_directly(ctx: ToolContext, tool: str, asked_re: re.Pattern[str], asked_first: tuple[str, ...]) -> bool:
    """The person's latest message asks for this run (`asked_re`), and `tool` has not been run or proposed since. Calls
    that only came back with a question for the person (their row says one of `asked_first`) don't count."""
    with store.get_session() as s:
        chat = s.query(AgentMessage).filter(AgentMessage.conversation_id == ctx.conversation_id)
        message = chat.filter(AgentMessage.role == "user").order_by(AgentMessage.id.desc()).first()
        if message is None:
            return False
        text = "".join(b.get("text", "") for b in message.content or [] if b.get("type") == "text")
        if not asked_re.match(text):
            return False
        for m in chat.filter(AgentMessage.role == "tool", AgentMessage.id > message.id):
            meta = m.meta or {}
            if (meta.get("confirm") or {}).get("name") == tool:
                return False
            for done in (meta.get("tools") or {}).values():
                if done.get("name") == tool and done.get("summary") not in asked_first:
                    return False
    return True
