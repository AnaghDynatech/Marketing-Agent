"""The Assistant page's API (backend/agent): chats, sending a message or answers, Stop, the live stream of a run, and
the shared notebook.

- Everyone signed in can use the Assistant. A chat is private to the person who started it: anyone else (an Admin
  too) gets 404. Outside the server a chat goes by its random UUID (public_id), never by its number.
- A message starts a run in the background (agent/runs.py) and returns its id at once; the page then reads
  GET /assistant/runs/{id}/events, a live stream (server-sent events) it can re-attach to after a reload.
- Notebook: anyone can add a note; only a Marketing Head, Director or Admin can change or archive one. Every change
  is in the Activity log.
- Files: people add files to their chat as reference material (agent/files.py), then send them with a message. A
  file is private like its chat (anyone else, an Admin too, gets 404), read back only by its id, and deleted with the
  chat.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from agent import files as chat_files
from agent import store
from agent.loop import NEW_CHAT_TITLE, Person, message_dict
from agent.notebook import (
    NOTE_KINDS, NoteError, NoteRightsError, add_note, can_edit_notes, change_note, note_dict, user_names,
)
from agent.runs import run_manager, sse_format
from agent.turns import TurnError, begin_turn, start_run
from app.auth import CurrentUser, get_current_user
from app.db.models import AgentConversation, AgentFile, AgentMessage, AgentNote, AgentRun, AgentTraceEvent

router = APIRouter(prefix="/assistant", tags=["assistant"])

PING_SECONDS = 15
RECENT_PROMPTS = 100  # messages the up arrow can bring back from the person's chats
POLL_SECONDS = 0.1


def _person(user: CurrentUser) -> Person:
    return Person(id=user.id, name=user.name, role=user.role, email=user.email or "")


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()


def _own_chat(session, chat_id: str, user: CurrentUser) -> AgentConversation:
    conv = session.query(AgentConversation).filter(AgentConversation.public_id == chat_id).one_or_none()
    if conv is None or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="Chat not found.")
    return conv


def _chat_dict(conv: AgentConversation) -> dict[str, Any]:
    active = run_manager.active_run(conv.id)
    return {
        "id": conv.public_id,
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


@router.get("/prompts")
def list_prompts(user: CurrentUser = Depends(get_current_user)) -> list[str]:
    """The person's own latest messages in all their chats, oldest first: the up arrow in the message box brings them
    back. Never anyone else's."""
    with store.get_session() as s:
        rows = (
            s.query(AgentMessage.content)
            .join(AgentConversation, AgentConversation.id == AgentMessage.conversation_id)
            .filter(AgentConversation.user_id == user.id, AgentMessage.role == "user")
            .order_by(AgentMessage.id.desc())
            .limit(RECENT_PROMPTS)
            .all()
        )
    texts = ["".join(b.get("text", "") for b in content or [] if b.get("type") == "text") for (content,) in rows]
    return [t for t in reversed(texts) if t.strip()]


@router.post("/conversations", status_code=201)
def create_chat(body: NewChat, user: CurrentUser = Depends(get_current_user)) -> dict:
    with store.get_session() as s:
        conv = AgentConversation(user_id=user.id, title=(body.title or "").strip() or NEW_CHAT_TITLE)
        s.add(conv)
        s.flush()
        s.refresh(conv)
        return _chat_dict(conv)


@router.get("/conversations/{chat_id}")
def get_chat(chat_id: str, user: CurrentUser = Depends(get_current_user)) -> dict:
    """The chat and its messages from the first to the newest (the path to current_leaf_id)."""
    with store.get_session() as s:
        conv = _own_chat(s, chat_id, user)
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


@router.patch("/conversations/{chat_id}")
def rename_chat(chat_id: str, body: RenameChat, user: CurrentUser = Depends(get_current_user)) -> dict:
    with store.get_session() as s:
        conv = _own_chat(s, chat_id, user)
        conv.title = body.title.strip() or NEW_CHAT_TITLE
        s.flush()
        s.refresh(conv)
        return _chat_dict(conv)


@router.delete("/conversations/{chat_id}", status_code=204)
def delete_chat(chat_id: str, user: CurrentUser = Depends(get_current_user)) -> None:
    """Deletes the chat with its messages, runs, traces and files (the files on disk too). Notes saved from it stay in
    the notebook, and posts made with its files keep what they took from them."""
    with store.get_session() as s:
        conversation_id = _own_chat(s, chat_id, user).id
    handle = run_manager.active_run(conversation_id)
    if handle is not None:
        run_manager.cancel(conversation_id)
        handle.join(10)  # let the run stop before its chat goes
    with store.get_session() as s:
        stored = [p for (p,) in s.query(AgentFile.stored_path).filter(AgentFile.conversation_id == conversation_id)]
        s.query(AgentFile).filter(AgentFile.conversation_id == conversation_id).delete(synchronize_session=False)
        run_ids = [r for (r,) in s.query(AgentRun.id).filter(AgentRun.conversation_id == conversation_id)]
        if run_ids:
            s.query(AgentTraceEvent).filter(AgentTraceEvent.run_id.in_(run_ids)).delete(synchronize_session=False)
        s.query(AgentRun).filter(AgentRun.conversation_id == conversation_id).delete(synchronize_session=False)
        s.query(AgentMessage).filter(AgentMessage.conversation_id == conversation_id).delete(synchronize_session=False)
        s.query(AgentConversation).filter(AgentConversation.id == conversation_id).delete(synchronize_session=False)
    for path in stored:  # once the rows are gone
        chat_files.remove_stored(path)


# ---------------------------------------------------------------------------
# messages, answers, Stop


class SendMessage(BaseModel):
    text: str = ""
    # Files added to this chat and not sent yet (POST .../files); a message can be files alone.
    file_ids: list[int] = Field(default_factory=list, max_length=chat_files.MAX_FILES_PER_MESSAGE)


class SendAnswers(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)
    note: str | None = None


class SendDecision(BaseModel):
    approved: bool
    note: str | None = None


def _start(chat_id: str, user: CurrentUser, **kwargs: Any) -> dict:
    person = _person(user)
    with store.get_session() as s:
        conversation_id = _own_chat(s, chat_id, user).id
    try:
        turn = begin_turn(conversation_id, person, **kwargs)
        start_run(turn, person)
    except TurnError as e:
        raise _turn_error(e) from e
    return {"run_id": turn.run_id, "message": turn.message}


@router.post("/conversations/{chat_id}/messages", status_code=202)
def send_message(chat_id: str, body: SendMessage, user: CurrentUser = Depends(get_current_user)) -> dict:
    """Sends a message, with the files in file_ids, and starts the Assistant's reply. While the Assistant is waiting
    for answers to its questions, the message is taken as the answer."""
    return _start(chat_id, user, text=body.text, file_ids=body.file_ids)


@router.post("/conversations/{chat_id}/answer", status_code=202)
def answer_questions(chat_id: str, body: SendAnswers, user: CurrentUser = Depends(get_current_user)) -> dict:
    """Answers the Assistant's waiting questions (question -> answer; none = skipped) and lets it carry on."""
    return _start(chat_id, user, answers=body.answers, note=body.note)


@router.post("/conversations/{chat_id}/confirm", status_code=202)
def confirm_action(chat_id: str, body: SendDecision, user: CurrentUser = Depends(get_current_user)) -> dict:
    """Go ahead (approved) or Not now on the action the Assistant is waiting to do (making a post, submitting it).
    Go ahead runs it in the reply this starts; Not now tells the Assistant, which carries on without it."""
    return _start(chat_id, user, approved=body.approved, note=body.note)


@router.post("/conversations/{chat_id}/stop")
def stop_reply(chat_id: str, user: CurrentUser = Depends(get_current_user)) -> dict:
    with store.get_session() as s:
        conversation_id = _own_chat(s, chat_id, user).id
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
# files in a chat


def _own_file(session, file_id: int, user: CurrentUser) -> AgentFile:
    """A file of one of the person's own chats; anyone else (an Admin too) gets 404, as for the chat."""
    f = session.get(AgentFile, file_id)
    conv = session.get(AgentConversation, f.conversation_id) if f is not None else None
    if f is None or f.user_id != user.id or conv is None or conv.user_id != user.id:
        raise HTTPException(status_code=404, detail="File not found.")
    return f


@router.post("/conversations/{chat_id}/files", status_code=201)
def upload_file(
    chat_id: str,
    file: UploadFile = File(...),
    folder: str | None = Form(None, max_length=1000),
    user: CurrentUser = Depends(get_current_user),
) -> dict:
    """Adds a file to the chat (it is sent with the next message): checked, its text read (an image described), and
    kept under a name the server makes. `folder`: the folder it came from, when a folder was added (shown only)."""
    with store.get_session() as s:
        conversation_id = _own_chat(s, chat_id, user).id
        count = s.query(AgentFile).filter(AgentFile.conversation_id == conversation_id).count()
    if count >= chat_files.MAX_FILES_PER_CHAT:
        raise HTTPException(
            status_code=409,
            detail=f"This chat already has {chat_files.MAX_FILES_PER_CHAT} files, the most it can hold. Remove some, "
            "or start a new chat.",
        )
    data = file.file.read(chat_files.MAX_FILE_BYTES + 1)
    try:
        ready = chat_files.prepare(file.filename, folder, data)  # no session held: an image takes a model call
    except chat_files.FileRejected as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    stored = chat_files.store_bytes(ready.ext, data)
    try:
        with store.get_session() as s:
            _own_chat(s, chat_id, user)  # still there
            row = AgentFile(
                conversation_id=conversation_id, user_id=user.id, name=ready.name, folder=ready.folder,
                kind=ready.kind, ext=ready.ext, size_bytes=len(data), stored_path=stored, text=ready.text,
                parts=ready.parts, status="ready", meta=ready.meta,
            )
            s.add(row)
            s.flush()
            s.refresh(row)
            return chat_files.file_dict(row, chat_id)
    except Exception:
        chat_files.remove_stored(stored)
        raise


@router.get("/conversations/{chat_id}/files")
def list_files(chat_id: str, user: CurrentUser = Depends(get_current_user)) -> list[dict]:
    """The chat's files, the oldest first: sent ones (message_id) and ones waiting for the next message."""
    with store.get_session() as s:
        conversation_id = _own_chat(s, chat_id, user).id
        rows = s.query(AgentFile).filter(AgentFile.conversation_id == conversation_id).order_by(AgentFile.id).all()
        return [chat_files.file_dict(f, chat_id) for f in rows]


@router.delete("/files/{file_id}", status_code=204)
def delete_file(file_id: int, user: CurrentUser = Depends(get_current_user)) -> None:
    """Removes a file from its chat (and from disk). A message it was sent with still names it; posts made with it
    keep what they took from it."""
    with store.get_session() as s:
        f = _own_file(s, file_id, user)
        stored = f.stored_path
        s.delete(f)
    chat_files.remove_stored(stored)


@router.get("/files/{file_id}/download")
def download_file(file_id: int, user: CurrentUser = Depends(get_current_user)) -> FileResponse:
    """The file as it was added, as a download (never shown inline)."""
    with store.get_session() as s:
        f = _own_file(s, file_id, user)
        stored, name, ext = f.stored_path, f.name, f.ext
    path = chat_files.stored_file(stored)
    if path is None:
        raise HTTPException(status_code=404, detail="The file is no longer on the server.")
    return FileResponse(
        path,
        media_type=chat_files.MEDIA_TYPES.get(ext, "application/octet-stream"),
        filename=name,
        content_disposition_type="attachment",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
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
def update_note(note_id: int, body: NoteChange, user: CurrentUser = Depends(get_current_user)) -> dict:
    """A Marketing Head, Director or Admin may change any note; anyone signed in may change a content rule or a
    content angle."""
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
    except NoteRightsError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except NoteError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
