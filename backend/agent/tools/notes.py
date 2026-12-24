"""save_note / update_note / read_note: the Assistant keeps Marketing's notebook (agent/notebook.py) up to date."""
from __future__ import annotations

from typing import Any

from agent import store
from agent.notebook import KIND_LABELS, NO_EDIT_RIGHTS, NOTE_KINDS, NoteError, NoteRightsError, add_note, change_note
from agent.outcome import ToolOutcome
from agent.tools.registry import STR, ToolContext, obj, register
from app.db.models import AgentNote


@register(
    "save_note",
    "Save something lasting to the Marketing notebook, which every chat sees: a rule Marketing gives (e.g. 'never "
    "mention AWS or Google'), a writing preference, a decision, a company fact that is not in the data, a name or term "
    "correction (glossary), or an open question. A content rule (kind content_rule) is how posts should read from now "
    "on (tone, wording to prefer, how hooks or closings feel, what to stress): the Content Agent and the Edit Agent "
    "follow it in every new post and edit; a number or a word to avoid is a setting instead (change_content_setting). "
    "A content angle (kind content_angle) is one way Marketing builds a one-pager's page: its title (at most 30 "
    "characters) names it, and its content says, in this order, Use when, Pull from the sources, Title style, "
    "Introduction, Section 1, Section 2 and an Example page; the Content Agent picks one for each new post from the "
    "topic's sources. "
    "Save only what should still apply in future chats, never one-off requests or small talk. Check the notebook first: if a note on the same subject exists, use update_note instead "
    "of adding one that contradicts it. Tell the person what you saved.",
    obj(
        {
            "kind": {"type": "string", "enum": list(NOTE_KINDS)},
            "title": {"type": "string", "description": "Short title, e.g. 'No competitor platforms'"},
            "content": {"type": "string", "description": "The note itself, in one or two plain sentences"},
            "source_refs": {
                "type": "array", "items": STR,
                "description": "Where it comes from, e.g. ['Ada in chat, 22 Dec', 'post 45 review']",
            },
        },
        ["kind", "title", "content"],
    ),
    label=lambda a: f"Saving to the notebook: {a.get('title', '')}",
)
def t_save_note(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    try:
        with store.get_session() as s:
            note = add_note(
                s, kind=a["kind"], title=a["title"], content=a["content"], source_refs=a.get("source_refs"),
                user_id=ctx.user_id, by_assistant=True, conversation_id=ctx.conversation_id,
            )
            note_id, kind, title = note.id, note.kind, note.title
    except NoteError as e:
        return ToolOutcome.error(str(e))
    ctx.emit("notebook_updated", note_id=note_id, kind=kind, title=title)
    return ToolOutcome.text(
        f"Saved note {note_id} ({KIND_LABELS.get(kind, kind)}: {title}). Tell the person you saved it.",
        summary=f"Noted: {title}",
    )


@register(
    "update_note",
    "Change, resolve or archive a notebook note by its id, e.g. when Marketing changes a rule or an open question is "
    "answered. Archive a note that no longer applies instead of saving a contradicting one. Anyone may change or "
    "archive a content rule or a content angle; other notes only a Marketing Head, Director or Admin: if the person "
    "in this chat is not one, tell them who can. To change part of a content angle, read it whole first (read_note) "
    "and give its whole new content.",
    obj(
        {
            "note_id": {"type": "integer"},
            "title": STR,
            "content": STR,
            "kind": {"type": "string", "enum": list(NOTE_KINDS)},
            "status": {"type": "string", "enum": ["active", "open", "resolved", "archived"]},
        },
        ["note_id"],
    ),
    label=lambda a: f"Updating note {a.get('note_id', '')}",
)
def t_update_note(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    try:
        with store.get_session() as s:
            note = s.get(AgentNote, a["note_id"])
            if note is None:
                return ToolOutcome.error(f"There is no note {a['note_id']}.")
            changed = change_note(
                s, note, changes={k: a.get(k) for k in ("title", "content", "kind", "status")},
                user_id=ctx.user_id, user_role=ctx.user_role, by_assistant=True,
            )
            note_id, kind, title, status = note.id, note.kind, note.title, note.status
    except NoteRightsError:
        return ToolOutcome.error(
            f"{NO_EDIT_RIGHTS} {ctx.user_name}, the person in this chat, can't change this note: tell them so, and "
            "that a Marketing Head, Director or Admin can change it on the Assistant page's notebook."
        )
    except NoteError as e:
        return ToolOutcome.error(str(e))
    if not changed:
        return ToolOutcome.text(f"Note {note_id} already says that; nothing changed.", summary="No change")
    ctx.emit("notebook_updated", note_id=note_id, kind=kind, title=title)
    verb = "Archived" if changed == ["status"] and status == "archived" else "Updated"
    return ToolOutcome.text(f"{verb} note {note_id} ({', '.join(changed)}).", summary=f"{verb} note: {title}")


@register(
    "read_note",
    "Read one notebook note whole, by its id. The notebook in the snapshot shows a content angle in short (its title "
    "and Use when line): read it before you change it or when the person asks what it says.",
    obj({"note_id": {"type": "integer"}}, ["note_id"]),
    label=lambda a: f"Reading note {a.get('note_id', '')}",
)
def t_read_note(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    with store.get_session() as s:
        note = s.get(AgentNote, a["note_id"])
        if note is None:
            return ToolOutcome.error(f"There is no note {a['note_id']}.")
        kind, title, content, status = note.kind, note.title, note.content, note.status
    shown = f" [{status}]" if status not in ("active", "") else ""
    return ToolOutcome.text(f"Note {a['note_id']} ({KIND_LABELS.get(kind, kind)}{shown}): {title}\n\n{content}",
                            summary=f"Read note: {title}")
