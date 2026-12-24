"""The Assistant's notebook: Marketing's lasting rules, preferences, decisions, facts, name/term corrections and open
questions, shared by every chat and shown to the model at the start of each turn (archived notes are not).

Who may do what (the user's choice, 22 Dec 2026):
- anyone signed in, and the Assistant working in someone's chat, can ADD a note;
- only a Marketing Head, Director or Admin can CHANGE or ARCHIVE one (the Assistant only when the chat is theirs),
  except a content rule (kind "content_rule": how posts read, given to the Content and Edit Agents; 24 Dec 2026) and a
  content angle (kind "content_angle": a way Marketing builds a one-pager's page, content_agent/page_angles.py; 24 Dec
  2026), which anyone signed in can change or archive too. At most STYLE_NOTES_MAX content rules and LIVE_ANGLES_MAX
  content angles are live at once, and an angle's title is at most ANGLE_TITLE_MAX characters and its own (each
  version keeps it).
The model sees a content angle in short (its title and "Use when" line); read_note gives the whole note.
Every change writes an audit_log row (assistant_note_added / _changed / _archived), listed in the Activity log.
"""
from __future__ import annotations

from typing import Any

from app.db.models import AgentNote, AuditLog, User
from content_agent.page_angles import ANGLE_TITLE_MAX, CONTENT_ANGLE_KIND, LIVE_ANGLES_MAX, use_when
from content_agent.rules import CONTENT_RULE_KIND, STYLE_NOTES_MAX

NOTE_KINDS = ("rule", "preference", "decision", "fact", "glossary", "open_question", CONTENT_RULE_KIND,
              CONTENT_ANGLE_KIND)
# The kinds anyone signed in may change or archive (the user's choice, 24 Dec 2026): how posts read and how pages are
# built.
OPEN_KINDS = (CONTENT_RULE_KIND, CONTENT_ANGLE_KIND)
NOTE_STATUSES = ("active", "open", "resolved", "archived")
EDIT_ROLES = ("marketing_head", "director", "admin")
KIND_LABELS = {
    "rule": "Rule",
    "preference": "Preference",
    "decision": "Decision",
    "fact": "Fact",
    "glossary": "Name or term",
    "open_question": "Open question",
    CONTENT_RULE_KIND: "Content rule",
    CONTENT_ANGLE_KIND: "Content angle",
}
NO_EDIT_RIGHTS = ("Only a Marketing Head, Director or Admin can change or archive this note (anyone can change a "
                  "content rule or a content angle).")
TOO_MANY_RULES = (f"The notebook holds {STYLE_NOTES_MAX} content rules at most, since every one goes into every post. "
                  "Change or archive one first.")
TOO_MANY_ANGLES = (f"The notebook holds {LIVE_ANGLES_MAX} content angles at most, since every one goes into each "
                   "post's brief. Change or archive one first.")
ANGLE_TITLE_TOO_LONG = (f"A content angle's title is at most {ANGLE_TITLE_MAX} characters, since each version keeps it "
                        "(for example \"Problem to fix\").")
ANGLE_TITLE_TAKEN = "A live content angle already has this title; give this one its own."
_LIVE_CAPS = {CONTENT_RULE_KIND: (STYLE_NOTES_MAX, TOO_MANY_RULES), CONTENT_ANGLE_KIND: (LIVE_ANGLES_MAX, TOO_MANY_ANGLES)}


class NoteError(ValueError):
    """A note that can't be saved as asked (the message says why, in plain words)."""


class NoteRightsError(NoteError):
    """The person may not change this note."""


def can_edit_notes(role: str | None) -> bool:
    return role in EDIT_ROLES


def can_edit_note(role: str | None, note: AgentNote) -> bool:
    """Anyone may change or archive a content rule or a content angle; other notes need a Marketing Head, Director or
    Admin."""
    return can_edit_notes(role) or note.kind in OPEN_KINDS


def _live_count(session, kind: str) -> int:
    return session.query(AgentNote).filter(AgentNote.kind == kind, AgentNote.status != "archived").count()


def _check_angle_title(session, title: str, note_id: int | None = None) -> None:
    """A content angle's title fits post_versions.angle and is not another live angle's."""
    if len(title) > ANGLE_TITLE_MAX:
        raise NoteError(ANGLE_TITLE_TOO_LONG)
    key = " ".join(title.lower().split())
    for other in session.query(AgentNote).filter(AgentNote.kind == CONTENT_ANGLE_KIND, AgentNote.status != "archived"):
        if other.id != note_id and " ".join(other.title.lower().split()) == key:
            raise NoteError(ANGLE_TITLE_TAKEN)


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
    if kind in _LIVE_CAPS and _live_count(session, kind) >= _LIVE_CAPS[kind][0]:
        raise NoteError(_LIVE_CAPS[kind][1])
    if kind == CONTENT_ANGLE_KIND:
        _check_angle_title(session, title)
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
    Raises NoteRightsError when the person may not change this note (a content rule or a content angle stays one
    unless an editor changes it), NoteError when a value is not allowed."""
    if not can_edit_notes(user_role) and (
        note.kind not in OPEN_KINDS or changes.get("kind") not in (None, note.kind)
    ):
        raise NoteRightsError(NO_EDIT_RIGHTS)
    was = (note.kind, note.status != "archived")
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
    live = note.status != "archived"
    if live and note.kind in _LIVE_CAPS and was != (note.kind, True):
        session.flush()  # the count below includes this note as it is now
        if _live_count(session, note.kind) > _LIVE_CAPS[note.kind][0]:
            raise NoteError(_LIVE_CAPS[note.kind][1])
    if live and note.kind == CONTENT_ANGLE_KIND and ({"title", "kind", "status"} & set(changed)):
        _check_angle_title(session, note.title, note.id)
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
        # A content angle is long (a whole example page): shown in short, read_note gives all of it.
        content = (f"Use when: {use_when(n.content)} (the whole note: read_note {n.id})"
                   if n.kind == CONTENT_ANGLE_KIND else n.content)
        lines.append(f"- [note {n.id}] {n.kind}{status} - {n.title}: {content}{refs}")
    return "\n".join(lines)
