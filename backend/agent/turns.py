"""Starting a turn: save what the person sent (a message, or the answers to the Assistant's questions), create the run
row, and start the run in the background (agent/runs.py). Used by the Assistant API and the command-line check.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from agent import store
from agent.llm import get_provider
from agent.loop import Person, message_dict, run_agent
from agent.runs import RunBusy, RunHandle, run_manager
from app.db.models import AgentConversation, AgentMessage, AgentRun

BUSY = "The Assistant is still answering in this chat. Wait for it, or press Stop."
MAX_MESSAGE_CHARS = 20_000


class TurnError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


@dataclass
class TurnStart:
    run_id: int
    conversation_id: int
    trigger_message_id: int
    message: dict[str, Any]  # the person's new message, or the question message their answers completed


def complete_pending_question(leaf: AgentMessage, answers: dict[str, str] | None, note: str | None) -> None:
    """Fill the pending ask_user result of a tool message (inside the caller's session)."""
    lines: list[str] = []
    if answers:
        lines.append("The person answered:")
        lines.extend(f"- {q} -> {a}" for q, a in answers.items())
    if note:
        lines.append(("Also, the person added: " if answers else "The person replied: ") + note)
    if not lines:
        lines.append("The person skipped these questions.")
    content = []
    for b in leaf.content or []:
        if b.get("type") == "tool_result" and b.get("pending"):
            b = {
                "type": "tool_result", "tool_use_id": b["tool_use_id"], "is_error": False,
                "content": [{"type": "text", "text": "\n".join(lines)}],
            }
        content.append(b)
    leaf.content = content
    leaf.status = "complete"
    leaf.meta = {**(leaf.meta or {}), "answers": answers or {}, "answer_note": note or ""}


def begin_turn(
    conversation_id: int,
    person: Person,
    *,
    text: str | None = None,
    answers: dict[str, str] | None = None,
    note: str | None = None,
) -> TurnStart:
    """Save the person's message (or answers) and a new run row. `answers` given: an answer to the pending questions.
    A message typed while questions are waiting is taken as the answer, as in Docupilot."""
    text = (text or "").strip()
    note = (note or "").strip() or None
    if answers is None and not text:
        raise TurnError(400, "Write a message first.")
    if len(text) > MAX_MESSAGE_CHARS or len(note or "") > MAX_MESSAGE_CHARS:
        raise TurnError(400, f"That message is too long (at most {MAX_MESSAGE_CHARS:,} characters).")
    if run_manager.active_run(conversation_id) is not None:
        raise TurnError(409, BUSY)
    now = datetime.now(timezone.utc)
    with store.get_session() as s:
        conv = s.get(AgentConversation, conversation_id)
        if conv is None or conv.user_id != person.id:
            raise TurnError(404, "Chat not found.")
        leaf = s.get(AgentMessage, conv.current_leaf_id) if conv.current_leaf_id else None
        pending = leaf if leaf is not None and leaf.role == "tool" and leaf.status == "pending" else None
        if answers is not None:
            if pending is None:
                raise TurnError(409, "There is no question waiting for an answer in this chat.")
            complete_pending_question(pending, {str(k): str(v) for k, v in answers.items() if str(v).strip()}, note)
            trigger = pending
        elif pending is not None:
            complete_pending_question(pending, None, text)
            trigger = pending
        else:
            trigger = AgentMessage(
                conversation_id=conv.id, parent_id=conv.current_leaf_id, role="user",
                content=[{"type": "text", "text": text}], status="complete", meta={}, created_at=now,
            )
            s.add(trigger)
            s.flush()
            conv.current_leaf_id = trigger.id
        conv.updated_at = now
        run = AgentRun(
            conversation_id=conv.id, user_id=person.id, trigger_message_id=trigger.id, status="running",
            model=get_provider().model or "",
        )
        s.add(run)
        s.flush()
        return TurnStart(
            run_id=run.id, conversation_id=conv.id, trigger_message_id=trigger.id,
            message=message_dict(trigger, now),
        )


def start_run(turn: TurnStart, person: Person) -> RunHandle:
    """Start the turn's run in the background."""
    try:
        return run_manager.start(
            turn.run_id, turn.conversation_id, person.id,
            lambda handle: run_agent(handle, turn.conversation_id, turn.trigger_message_id, person),
        )
    except RunBusy as e:  # another request started a run between begin_turn and here
        with store.get_session() as s:
            s.query(AgentRun).filter(AgentRun.id == turn.run_id).update(
                {AgentRun.status: "error", AgentRun.error: str(e), AgentRun.ended_at: datetime.now(timezone.utc)},
                synchronize_session=False,
            )
        raise TurnError(409, BUSY) from e
