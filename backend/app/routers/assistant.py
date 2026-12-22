"""The Assistant page's API (backend/agent): chats, sending a message or answers, Stop, the live stream of a run, and
the shared notebook.

- Everyone signed in can use the Assistant. A chat is private to the person who started it: anyone else (an Admin
  too) gets 404.
- A message starts a run in the background (agent/runs.py) and returns its id at once; the page then reads
  GET /assistant/runs/{id}/events, a live stream (server-sent events) it can re-attach to after a reload.
- Notebook: anyone can add a note; only a Marketing Head, Director or Admin can change or archive one. Every change
  is in the Activity log.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from agent import store
from agent.loop import NEW_CHAT_TITLE, Person, message_dict
from agent.notebook import (
    EDIT_ROLES, NOTE_KINDS, NoteError, add_note, can_edit_notes, change_note, note_dict, user_names,
)
from agent.runs import run_manager, sse_format
from agent.turns import TurnError, begin_turn, start_run
from app.auth import CurrentUser, get_current_user, require_roles
from app.db.models import AgentConversation, AgentMessage, AgentNote, AgentRun, AgentTraceEvent

router = APIRouter(prefix="/assistant", tags=["assistant"])

PING_SECONDS = 15
POLL_SECONDS = 0.1


def _person(user: CurrentUser) -> Person:
    return Person(id=user.id, name=user.name, role=user.role)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()


def _own_chat(session, conversation_id: int, user: CurrentUser) -> AgentConversation:
    conv = session.get(AgentConversation, conversation_id)
    if conv is None or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="Chat not found.")
    return conv


def _chat_dict(conv: AgentConversation) -> dict[str, Any]:
    active = run_manager.active_run(conv.id)
    return {
        "id": conv.id,
        "title": conv.title,
        "created_at": _iso(conv.created_at),
        "updated_at": _iso(conv.updated_at),
        "active_run_id": active.id if active is not None else None,
    }


def _turn_error(e: TurnError) -> HTTPException:
    return HTTPException(status_code=e.status_code, detail=e.message)


# ---------------------------------------------------------------------------
# chats


class NewChat(BaseModel):
    title: str | None = Field(None, max_length=200)


class RenameChat(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)


@router.get("/conversations")
def list_chats(user: CurrentUser = Depends(get_current_user)) -> list[dict]:
    with store.get_session() as s:
        rows = (
            s.query(AgentConversation)
            .filter(AgentConversation.user_id == user.id)
            .order_by(AgentConversation.updated_at.desc(), AgentConversation.id.desc())
            .limit(200)
            .all()
        )
        return [_chat_dict(c) for c in rows]


@router.post("/conversations", status_code=201)
def create_chat(body: NewChat, user: CurrentUser = Depends(get_current_user)) -> dict:
    with store.get_session() as s:
        conv = AgentConversation(user_id=user.id, title=(body.title or "").strip() or NEW_CHAT_TITLE)
        s.add(conv)
        s.flush()
        s.refresh(conv)
        return _chat_dict(conv)


@router.get("/conversations/{conversation_id}")
def get_chat(conversation_id: int, user: CurrentUser = Depends(get_current_user)) -> dict:
    """The chat and its messages from the first to the newest (the path to current_leaf_id)."""
    with store.get_session() as s:
        conv = _own_chat(s, conversation_id, user)
        rows = s.query(AgentMessage).filter(AgentMessage.conversation_id == conv.id).all()
        by_id = {m.id: m for m in rows}
        path: list[AgentMessage] = []
        cur = by_id.get(conv.current_leaf_id) if conv.current_leaf_id else None
        seen: set[int] = set()
        while cur is not None and cur.id not in seen:
            seen.add(cur.id)
            path.append(cur)
            cur = by_id.get(cur.parent_id) if cur.parent_id else None
        path.reverse()
        return {**_chat_dict(conv), "messages": [message_dict(m) for m in path]}


@router.patch("/conversations/{conversation_id}")
def rename_chat(conversation_id: int, body: RenameChat, user: CurrentUser = Depends(get_current_user)) -> dict:
    with store.get_session() as s:
        conv = _own_chat(s, conversation_id, user)
        conv.title = body.title.strip() or NEW_CHAT_TITLE
        s.flush()
        s.refresh(conv)
        return _chat_dict(conv)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_chat(conversation_id: int, user: CurrentUser = Depends(get_current_user)) -> None:
    """Deletes the chat with its messages, runs and traces. Notes saved from it stay in the notebook."""
    with store.get_session() as s:
        _own_chat(s, conversation_id, user)
    handle = run_manager.active_run(conversation_id)
    if handle is not None:
        run_manager.cancel(conversation_id)
        handle.join(10)  # let the run stop before its chat goes
    with store.get_session() as s:
        run_ids = [r for (r,) in s.query(AgentRun.id).filter(AgentRun.conversation_id == conversation_id)]
        if run_ids:
            s.query(AgentTraceEvent).filter(AgentTraceEvent.run_id.in_(run_ids)).delete(synchronize_session=False)
        s.query(AgentRun).filter(AgentRun.conversation_id == conversation_id).delete(synchronize_session=False)
        s.query(AgentMessage).filter(AgentMessage.conversation_id == conversation_id).delete(synchronize_session=False)
        s.query(AgentConversation).filter(AgentConversation.id == conversation_id).delete(synchronize_session=False)


# ---------------------------------------------------------------------------
# messages, answers, Stop


class SendMessage(BaseModel):
    text: str = Field(..., min_length=1)


class SendAnswers(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)
    note: str | None = None


def _start(conversation_id: int, user: CurrentUser, **kwargs: Any) -> dict:
    person = _person(user)
    try:
        turn = begin_turn(conversation_id, person, **kwargs)
        start_run(turn, person)
    except TurnError as e:
        raise _turn_error(e) from e
    return {"run_id": turn.run_id, "message": turn.message}


@router.post("/conversations/{conversation_id}/messages", status_code=202)
def send_message(conversation_id: int, body: SendMessage, user: CurrentUser = Depends(get_current_user)) -> dict:
    """Sends a message and starts the Assistant's reply. While the Assistant is waiting for answers to its questions,
    the message is taken as the answer."""
    return _start(conversation_id, user, text=body.text)


@router.post("/conversations/{conversation_id}/answer", status_code=202)
def answer_questions(conversation_id: int, body: SendAnswers, user: CurrentUser = Depends(get_current_user)) -> dict:
    """Answers the Assistant's waiting questions (question -> answer; none = skipped) and lets it carry on."""
    return _start(conversation_id, user, answers=body.answers, note=body.note)


@router.post("/conversations/{conversation_id}/stop")
def stop_reply(conversation_id: int, user: CurrentUser = Depends(get_current_user)) -> dict:
    with store.get_session() as s:
        _own_chat(s, conversation_id, user)
    return {"stopping": run_manager.cancel(conversation_id)}


@router.get("/runs/{run_id}/events")
async def run_events(
    run_id: int,
    request: Request,
    after: int = Query(0, ge=0),
    user: CurrentUser = Depends(get_current_user),
) -> StreamingResponse:
    """The run's events as a live stream (server-sent events), from number `after` on; it ends when the run ends.
    404 when the run is not live in this server (finished more than 15 minutes ago, or the server restarted): the
    page then reads the chat again."""
    handle = run_manager.get(run_id)
    if handle is None or handle.user_id != user.id:
        raise HTTPException(status_code=404, detail="This reply is no longer live.")

    async def stream():
        idx = after
        last_sent = time.monotonic()
        while True:
            events, done = handle.events_after(idx)
            for event in events:
                yield sse_format(idx, event)
                idx += 1
                last_sent = time.monotonic()
            if events:
                continue
            if done:
                break
            if await request.is_disconnected():
                break
            if time.monotonic() - last_sent >= PING_SECONDS:
                yield sse_format(-1, {"type": "ping"})
                last_sent = time.monotonic()
            await asyncio.sleep(POLL_SECONDS)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


# ---------------------------------------------------------------------------
# the notebook


class NewNote(BaseModel):
    kind: str = Field(..., pattern="^(" + "|".join(NOTE_KINDS) + ")$")
    title: str = Field(..., min_length=1, max_length=300)
    content: str = Field(..., min_length=1, max_length=4000)
    source_refs: list[str] = Field(default_factory=list, max_length=10)


class NoteChange(BaseModel):
    title: str | None = Field(None, max_length=300)
    content: str | None = Field(None, max_length=4000)
    kind: str | None = None
    status: str | None = None


def _notes_out(session, notes: list[AgentNote]) -> list[dict]:
    names = user_names(session, notes)
    return [note_dict(n, names) for n in notes]


@router.get("/notes")
def list_notes(
    include_archived: bool = False, user: CurrentUser = Depends(get_current_user)
) -> dict:
    with store.get_session() as s:
        q = s.query(AgentNote)
        if not include_archived:
            q = q.filter(AgentNote.status != "archived")
        notes = q.order_by(AgentNote.id.desc()).all()
        return {"can_edit": can_edit_notes(user.role), "notes": _notes_out(s, notes)}


@router.post("/notes", status_code=201)
def create_note(body: NewNote, user: CurrentUser = Depends(get_current_user)) -> dict:
    try:
        with store.get_session() as s:
            note = add_note(
                s, kind=body.kind, title=body.title, content=body.content, source_refs=body.source_refs,
                user_id=user.id, by_assistant=False,
            )
            s.flush()
            s.refresh(note)
            return _notes_out(s, [note])[0]
    except NoteError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.patch("/notes/{note_id}")
def update_note(
    note_id: int, body: NoteChange, user: CurrentUser = Depends(require_roles(*EDIT_ROLES))
) -> dict:
    try:
        with store.get_session() as s:
            note = s.get(AgentNote, note_id)
            if note is None:
                raise HTTPException(status_code=404, detail="Note not found.")
            change_note(
                s, note, changes=body.model_dump(exclude_none=True), user_id=user.id, user_role=user.role,
                by_assistant=False,
            )
            s.flush()
            s.refresh(note)
            return _notes_out(s, [note])[0]
    except NoteError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
