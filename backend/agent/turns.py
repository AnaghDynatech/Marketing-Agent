"""Starting a turn: save what the person sent (a message, the answers to the Assistant's questions, or their go-ahead
for an action), create the run row, and start the run in the background (agent/runs.py). Used by the Assistant API
and the command-line check.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from agent import files as chat_files
from agent import store
from agent.llm import get_provider
from agent.loop import Person, message_dict, run_agent
from agent.runs import RunBusy, RunHandle, run_manager
from app.db.models import AgentConversation, AgentFile, AgentMessage, AgentRun

BUSY = "The Assistant is still answering in this chat. Wait for it, or press Stop."
MAX_MESSAGE_CHARS = 20_000
NOTHING_TO_CONFIRM = "There is nothing waiting for your go-ahead in this chat."
NOT_RUN_INTERRUPTED = "Not run: the reply stopped before this action could run. Propose it again if it is still wanted."
FILES_NOT_SENDABLE = (
    "Some of the files can't be sent: they were removed, or they belong to another chat. Add them again."
)
# What the model reads when the person says no to an action (the "Go ahead?" card).
DECLINED = (
    "The person pressed Not now, so this was not done. Accept it: reply in one short sentence, and don't propose it "
    "again or ask about it unless they bring it up."
)
DECLINED_INSTEAD = "The person did not go ahead with this action, so it was not done. They wrote instead: {note}"
DECLINED_FOR_FILES = "The person did not go ahead with this action, so it was not done. They sent files instead."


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


def complete_pending_question(
    leaf: AgentMessage, answers: dict[str, str] | None, note: str | None, files_block: str = ""
) -> None:
    """Fill the pending ask_user result of a tool message (inside the caller's session). `files_block`: the files the
    person sent with their reply (agent/files.py files_block)."""
    lines: list[str] = []
    if answers:
        lines.append("The person answered:")
        lines.extend(f"- {q} -> {a}" for q, a in answers.items())
    if note:
        lines.append(("Also, the person added: " if answers else "The person replied: ") + note)
    if files_block:
        if not lines:
            lines.append("The person replied with files instead of answering.")
        lines.append(files_block)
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


def _fill_pending(leaf: AgentMessage, text: str) -> list[dict[str, Any]]:
    content = []
    for b in leaf.content or []:
        if b.get("type") == "tool_result" and b.get("pending"):
            b = {
                "type": "tool_result", "tool_use_id": b["tool_use_id"], "is_error": False,
                "content": [{"type": "text", "text": text}],
            }
        content.append(b)
    return content


def decide_pending_action(leaf: AgentMessage, approved: bool, note: str | None, files_block: str = "") -> None:
    """Record the person's Go ahead / Not now on a waiting action (inside the caller's session). Go ahead leaves the
    placeholder for the run to fill (the action itself runs there, not in this request); Not now answers it, with
    what they wrote and the files they sent instead, if any."""
    confirm = dict((leaf.meta or {}).get("confirm") or {})
    confirm.update(decision="approved" if approved else "declined", note=note or "")
    if not approved:
        text = DECLINED_INSTEAD.format(note=note) if note else (DECLINED_FOR_FILES if files_block else DECLINED)
        leaf.content = _fill_pending(leaf, text + (f"\n{files_block}" if files_block else ""))
        leaf.status = "complete"
    leaf.meta = {**(leaf.meta or {}), "confirm": confirm}


def _files_to_send(session, conversation_id: int, user_id: int, file_ids: list[int]) -> list[AgentFile]:
    """The files of this chat named in a message, in the order given: each one added by the person and not sent
    before."""
    if not file_ids:
        return []
    rows = {f.id: f for f in session.query(AgentFile).filter(AgentFile.id.in_(file_ids))}
    for i in file_ids:
        f = rows.get(i)
        if f is None or f.conversation_id != conversation_id or f.user_id != user_id or f.status != "ready":
            raise TurnError(400, FILES_NOT_SENDABLE)
        if f.message_id is not None:
            raise TurnError(400, f"{f.name} was sent already: ask about it in the chat.")
    return [rows[i] for i in file_ids]


def _waiting_action(leaf: AgentMessage | None) -> dict[str, Any] | None:
    confirm = (leaf.meta or {}).get("confirm") if leaf is not None else None
    return confirm if confirm else None


def begin_turn(
    chat: int | str,
    person: Person,
    *,
    text: str | None = None,
    answers: dict[str, str] | None = None,
    note: str | None = None,
    approved: bool | None = None,
    file_ids: list[int] | None = None,
) -> TurnStart:
    """Save the person's message (or answers, or go-ahead) and a new run row. `answers` given: an answer to the pending
    questions; `approved` given: Go ahead (True) or Not now (False) on the waiting action. A message typed while
    questions are waiting is taken as the answer, as in Docupilot; typed while an action waits, it means "not that".
    `file_ids`: files added to the chat that go with the message (a message can be files alone). `chat`: the chat's id,
    or its public id, as in the address. The person waits for this, and each trip to the database takes a moment: the
    chat and its last message are read together."""
    text = (text or "").strip()
    note = (note or "").strip() or None
    file_ids = list(dict.fromkeys(file_ids or []))
    if file_ids and (answers is not None or approved is not None):
        raise TurnError(400, "Files can be sent only with a message.")
    if answers is None and approved is None and not text and not file_ids:
        raise TurnError(400, "Write a message first.")
    if len(text) > MAX_MESSAGE_CHARS or len(note or "") > MAX_MESSAGE_CHARS:
        raise TurnError(400, f"That message is too long (at most {MAX_MESSAGE_CHARS:,} characters).")
    if len(file_ids) > chat_files.MAX_FILES_PER_MESSAGE:
        raise TurnError(400, f"Send at most {chat_files.MAX_FILES_PER_MESSAGE} files with one message.")
    now = datetime.now(timezone.utc)
    with store.get_session() as s:
        found = (
            s.query(AgentConversation, AgentMessage)
            .outerjoin(AgentMessage, AgentMessage.id == AgentConversation.current_leaf_id)
            .filter((AgentConversation.public_id if isinstance(chat, str) else AgentConversation.id) == chat)
            .one_or_none()
        )
        if found is None or found[0].user_id != person.id:
            raise TurnError(404, "Chat not found.")
        conv, leaf = found
        if run_manager.active_run(conv.id) is not None:
            raise TurnError(409, BUSY)
        attached = _files_to_send(s, conv.id, person.id, file_ids)
        files_block = chat_files.files_block(attached) if attached else ""
        pending = leaf if leaf is not None and leaf.role == "tool" and leaf.status == "pending" else None
        action = _waiting_action(pending)
        if action is not None and action.get("decision") == "approved":
            # Allowed, but the reply stopped before it ran (the app restarted): it is not run now without asking.
            pending.content = _fill_pending(pending, NOT_RUN_INTERRUPTED)
            pending.status = "complete"
            pending.meta = {**(pending.meta or {}), "confirm": {**action, "ran": False, "interrupted": True}}
            pending, action = None, None
        if approved is not None:
            if action is None:
                raise TurnError(409, NOTHING_TO_CONFIRM)
            decide_pending_action(pending, approved, note)
            trigger = pending
        elif answers is not None:
            if pending is None or action is not None:
                raise TurnError(409, "There is no question waiting for an answer in this chat.")
            complete_pending_question(pending, {str(k): str(v) for k, v in answers.items() if str(v).strip()}, note)
            trigger = pending
        elif action is not None:
            decide_pending_action(pending, False, text, files_block)
            trigger = pending
        elif pending is not None:
            complete_pending_question(pending, None, text, files_block)
            trigger = pending
        else:
            trigger = AgentMessage(
                conversation_id=conv.id, parent_id=conv.current_leaf_id, role="user",
                content=[{"type": "text", "text": text}] if text else [], status="complete",
                # The model reads the files after the message (agent/context.py); the page shows them under it.
                meta={"files_block": files_block} if attached else {}, created_at=now,
            )
            s.add(trigger)
            s.flush()
            conv.current_leaf_id = trigger.id
        if attached:
            trigger.meta = {**(trigger.meta or {}), "files": [chat_files.file_ref(f) for f in attached]}
            for f in attached:
                f.message_id = trigger.id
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
