"""The Assistant's notebook: Marketing's lasting rules, preferences, decisions, facts, name/term corrections and open
questions, shared by every chat and shown to the model at the start of each turn (archived notes are not).

Who may do what (the user's choice, 22 Dec 2026):
- anyone signed in, and the Assistant working in someone's chat, can ADD a note;
- only a Marketing Head, Director or Admin can CHANGE or ARCHIVE one (the Assistant only when the chat is theirs).
Every change writes an audit_log row (assistant_note_added / _changed / _archived), listed in the Activity log.
"""
from __future__ import annotations

from typing import Any

from app.db.models import AgentNote, AuditLog, User

NOTE_KINDS = ("rule", "preference", "decision", "fact", "glossary", "open_question")
NOTE_STATUSES = ("active", "open", "resolved", "archived")
EDIT_ROLES = ("marketing_head", "director", "admin")
KIND_LABELS = {
    "rule": "Rule",
    "preference": "Preference",
    "decision": "Decision",
    "fact": "Fact",
    "glossary": "Name or term",
    "open_question": "Open question",
}
NO_EDIT_RIGHTS = "Only a Marketing Head, Director or Admin can change or archive a note."


class NoteError(ValueError):
    """A note that can't be saved as asked (the message says why, in plain words)."""


def can_edit_notes(role: str | None) -> bool:
    return role in EDIT_ROLES


def _clean(text: Any, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit] if limit <= 300 else str(text or "").strip()[:limit]


def note_dict(note: AgentNote, names: dict[int, str] | None = None) -> dict[str, Any]:
    names = names or {}
    return {
        "id": note.id,
        "kind": note.kind,
        "title": note.title,
        "content": note.content,
        "source_refs": list(note.source_refs or []),
        "status": note.status,
        "created_by": note.created_by,
        "by_user_id": note.by_user_id,
        "by_user_name": names.get(note.by_user_id) if note.by_user_id else None,
        "updated_by_name": names.get(note.updated_by_id) if note.updated_by_id else None,
        "conversation_id": note.conversation_id,
        "created_at": note.created_at.isoformat() if note.created_at else None,
        "updated_at": note.updated_at.isoformat() if note.updated_at else None,
    }


def user_names(session, notes: list[AgentNote]) -> dict[int, str]:
    ids = {uid for n in notes for uid in (n.by_user_id, n.updated_by_id) if uid}
    return {u.id: u.name for u in session.query(User).filter(User.id.in_(ids)).all()} if ids else {}


def live_notes(session) -> list[AgentNote]:
    """Every note the model should know: all but archived, oldest first."""
    return session.query(AgentNote).filter(AgentNote.status != "archived").order_by(AgentNote.id).all()


def _audit(session, action: str, note: AgentNote, user_id: int | None, by_assistant: bool, extra: dict | None = None) -> None:
    session.add(
        AuditLog(
            user_id=user_id,
            action=action,
            entity_type="assistant_note",
            entity_id=str(note.id),
            details={"kind": note.kind, "title": note.title, "by": "assistant" if by_assistant else "person", **(extra or {})},
        )
    )


def add_note(
    session,
    *,
    kind: str,
    title: str,
    content: str,
    source_refs: list[str] | None = None,
    status: str | None = None,
    user_id: int | None,
    by_assistant: bool,
    conversation_id: int | None = None,
    industry_id: int | None = None,
) -> AgentNote:
    if kind not in NOTE_KINDS:
        raise NoteError(f"The kind must be one of: {', '.join(NOTE_KINDS)}.")
    title = _clean(title, 300)
    content = _clean(content, 4000)
    if not title or not content:
        raise NoteError("A note needs a title and some content.")
    if status is None or status == "archived":
        status = "open" if kind == "open_question" else "active"
    if status not in NOTE_STATUSES:
        raise NoteError(f"The status must be one of: {', '.join(s for s in NOTE_STATUSES if s != 'archived')}.")
    note = AgentNote(
        industry_id=industry_id,
        kind=kind,
        title=title,
        content=content,
        source_refs=[_clean(r, 200) for r in (source_refs or []) if str(r).strip()][:10],
        status=status,
        created_by="assistant" if by_assistant else "person",
        by_user_id=user_id,
        conversation_id=conversation_id,
    )
    session.add(note)
    session.flush()
    _audit(session, "assistant_note_added", note, user_id, by_assistant)
    return note


def change_note(
    session,
    note: AgentNote,
    *,
    changes: dict[str, Any],
    user_id: int | None,
    user_role: str | None,
    by_assistant: bool,
) -> list[str]:
    """Apply `changes` (title, content, kind, status) to the note; returns the fields that changed.
    Raises NoteError when the person may not change notes or a value is not allowed."""
    if not can_edit_notes(user_role):
        raise NoteError(NO_EDIT_RIGHTS)
    changed: list[str] = []
    for field in ("title", "content", "kind", "status"):
        value = changes.get(field)
        if value is None:
            continue
        if field == "kind" and value not in NOTE_KINDS:
            raise NoteError(f"The kind must be one of: {', '.join(NOTE_KINDS)}.")
        if field == "status" and value not in NOTE_STATUSES:
            raise NoteError(f"The status must be one of: {', '.join(NOTE_STATUSES)}.")
        if field in ("title", "content"):
            value = _clean(value, 300 if field == "title" else 4000)
            if not value:
                raise NoteError(f"The {field} can't be empty.")
        if getattr(note, field) != value:
            setattr(note, field, value)
            changed.append(field)
    if not changed:
        return []
    note.updated_by_id = user_id
    archived = "status" in changed and note.status == "archived"
    action = "assistant_note_archived" if archived and changed == ["status"] else "assistant_note_changed"
    _audit(session, action, note, user_id, by_assistant, {"fields": changed, "status": note.status})
    return changed


def notebook_block(notes: list[AgentNote]) -> str:
    """The notebook as the model reads it (ids in brackets, so it can update a note)."""
    if not notes:
        return (
            "# Marketing notebook\n(empty - save Marketing's lasting rules, preferences, decisions, facts and name/term "
            "corrections here with save_note)"
        )
    lines = ["# Marketing notebook (shared by every chat; ids in brackets)"]
    for n in notes:
        status = f" [{n.status}]" if n.status not in ("active", "") else ""
        refs = f" (refs: {', '.join(n.source_refs)})" if n.source_refs else ""
        lines.append(f"- [note {n.id}] {n.kind}{status} - {n.title}: {n.content}{refs}")
    return "\n".join(lines)
