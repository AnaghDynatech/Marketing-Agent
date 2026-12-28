"""What the person's own message asks for in plain words: a run it already is the go-ahead for, so no "Go ahead?" card
is needed; and an action whose status has to be checked now, not remembered."""
from __future__ import annotations

import re

from agent import store
from agent.tools.registry import ToolContext
from app.db.models import AgentMessage

# A message that starts by asking to post, schedule, send for approval or take off LinkedIn: what the buttons and the
# "/" menu send (frontend/src/components/assistant/commands.ts), and the same typed by hand. "Post 80 looks good" and
# "post ideas" are not: there "post" is a thing.
_OPENING = (
    r"^\s*(?:(?:ok(?:ay)?|yes|yeah|now|then|so|and|but|please|kindly|just|can\s+you|could\s+you|will\s+you|try\s+to|"
    r"go\s+ahead\s+and)[\s,.:;!-]+)*"
)
_THING = r"(?:it|this|that|these|those|them|(?:(?:the|my|a|an|one)\s+)?(?:\w+\s+){0,3}?(?:posts?|videos?|version))\b"
ACTION_NOW_RE = re.compile(
    _OPENING
    + r"(?:"
    + rf"(?:re)?publish\s+{_THING}"
    + r"|post\s+(?:it|this|that|these|those|them|now|on\s+linkedin|(?:the|my|a|one)\s|(?:post|video|version)\b)"
    + rf"|(?:re)?schedule\s+{_THING}"
    + rf"|(?:re)?submit\s+{_THING}"
    + r"|send\b[^\n]{0,80}\b(?:approval|review|director|marketing)\b"
    + r"|(?:delete|remove|take)\b[^\n]{0,80}\blinkedin\b"
    + r")",
    re.IGNORECASE,
)
# What such a reply may start with: the action itself, which checks the post or video as it is now; finding the one they
# mean; or a question (which day and time).
CHECKS_NOW = (
    "submit_for_review", "publish_post", "schedule_post", "remove_post_from_linkedin",
    "submit_video_for_review", "post_video", "schedule_video", "remove_video_from_linkedin",
    "read_post", "search_posts", "read_video", "list_videos", "ask_user",
)


def asks_for_action_now(text: str) -> bool:
    """The person asks for something that depends on where a post or video stands right now. It may have been approved a
    moment ago on another page, so the reply has to look (agent/loop.py), whatever was said earlier in the chat."""
    return bool(ACTION_NOW_RE.match(text or ""))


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
