"""The content rules as the app keeps them (content_agent/rules.py says what they are).

- load_rules(session): the settings someone changed (the content_settings table) over their defaults, and the
  notebook's live content-rule notes. Read once for every new post, fresh version, edit and post check.
- set_setting / reset_setting: anyone signed in, in the Assistant's chat (agent/tools/content_rules.py) or its notebook
  (app/routers/content_rules.py). Every change writes an audit_log row (content_setting_changed), listed in the
  Activity log.

Until the content_settings table is created (scripts/create_agent_tables.py), every setting reads as its default and
a change is refused with a plain message.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

from sqlalchemy import inspect

from app.db.models import AgentNote, AuditLog, ContentSetting, User
from content_agent.config import MAX_VERSIONS_PER_POST, MIN_VERSIONS_PER_POST, load_config
from content_agent.llm_client import (
    ONE_PAGER_CTA_MAX_WORDS,
    ONE_PAGER_INTRO_WORDS,
    ONE_PAGER_ITEM_MAX_WORDS,
    ONE_PAGER_SECTION_COUNT,
    ONE_PAGER_SIZE,
    ONE_PAGER_SUBHEAD_MAX_WORDS,
    ONE_PAGER_TITLE_MAX_WORDS,
    ONE_PAGER_TOTAL_MAX_WORDS,
)
from content_agent.page_angles import CONTENT_ANGLE_KIND, LIVE_ANGLES_MAX, PageAngle, match_angle
from content_agent.rules import (
    CONTENT_RULE_KIND,
    DEFAULT_RULES,
    SETTINGS,
    STYLE_NOTES_LONG_CHARS,
    STYLE_NOTES_MAX,
    ContentRules,
    RuleValueError,
    StyleNote,
    allowed_text,
    check_value,
    normalize_phrase,
    summary_line,
    value_text,
)

logger = logging.getLogger(__name__)

SETTING_CHANGED = "content_setting_changed"
NO_TABLE = ("Content settings can't be saved yet: the content_settings table hasn't been created "
            "(python -m scripts.create_agent_tables).")

# The rules fixed in code, as the notebook shows them (read-only), so people know they exist and why they can't be
# changed by talking: a developer changes them.
FIXED_RULES: tuple[tuple[str, str], ...] = (
    ("Facts", "Every fact comes from the topic's sources, and each line names the source it is taken from; the app "
              "checks the quotes. A fact an event post needs but the sources don't give is written as TBC."),
    ("Names kept out", "No competitor or other platform names (in the text or the hashtags), no other companies' "
                       "customers or their figures, and no people's names."),
    ("The picture", "No human faces, no real product screenshots, and the app's own list of what a picture never "
                    "shows."),
    ("Contact details", "No links, emails or phone numbers in the caption or on the page: the app adds the website "
                        "and the logo."),
    ("What the page holds", f"On the {ONE_PAGER_SIZE[0]} × {ONE_PAGER_SIZE[1]} page: a Title of up to "
                            f"{ONE_PAGER_TITLE_MAX_WORDS} words, a Subtitle of up to {ONE_PAGER_SUBHEAD_MAX_WORDS}, an "
                            f"Introduction of {ONE_PAGER_INTRO_WORDS[0]} to {ONE_PAGER_INTRO_WORDS[1]}, "
                            f"{ONE_PAGER_SECTION_COUNT} sections of at most 6 items of up to "
                            f"{ONE_PAGER_ITEM_MAX_WORDS} words each, a Footer of up to {ONE_PAGER_CTA_MAX_WORDS}, and "
                            f"at most {ONE_PAGER_TOTAL_MAX_WORDS} words in all."),
    ("Writing basics", "US English and no emojis. The company is \"DynaTech Systems\" the first time, then "
                       "\"DynaTech\"."),
    ("Variety", "Each version's opening, closing and footer follow a different style, the examples are never copied, "
                "and each item sits in the right section."),
)

_table_ready = False


def table_ready(session) -> bool:
    """Whether the content_settings table is there (once it is, it stays, so a yes is remembered)."""
    global _table_ready
    if not _table_ready:
        try:
            _table_ready = inspect(session.get_bind()).has_table(ContentSetting.__tablename__)
        except Exception:  # the defaults keep posts going
            logger.warning("Could not look for the content_settings table", exc_info=True)
            return False
    return _table_ready


def base_rules() -> ContentRules:
    """The defaults. Versions per post starts at CONTENT_VERSIONS_PER_POST in backend/.env (within what Generate
    allows) until someone changes it."""
    count = max(MIN_VERSIONS_PER_POST, min(MAX_VERSIONS_PER_POST, load_config().versions_per_post))
    return replace(DEFAULT_RULES, versions_per_post=count)


def _rows(session) -> dict[str, ContentSetting]:
    if not table_ready(session):
        return {}
    return {row.key: row for row in session.query(ContentSetting).all() if row.key in SETTINGS}


def style_notes(session) -> list[AgentNote]:
    """The notebook's live content-rule notes, oldest first."""
    return (
        session.query(AgentNote)
        .filter(AgentNote.kind == CONTENT_RULE_KIND, AgentNote.status != "archived")
        .order_by(AgentNote.id)
        .all()
    )


def page_angles(session) -> list[PageAngle]:
    """The notebook's live content angles, oldest first: the ways Marketing builds a one-pager's page, which every new
    post and fresh version follows (content_agent/page_angles.py). The notebook keeps at most LIVE_ANGLES_MAX."""
    notes = (
        session.query(AgentNote)
        .filter(AgentNote.kind == CONTENT_ANGLE_KIND, AgentNote.status != "archived")
        .order_by(AgentNote.id)
        .all()
    )
    return [PageAngle(n.id, n.title, n.content) for n in notes][:LIVE_ANGLES_MAX]


def find_angle(session, title: str | None) -> tuple[PageAngle | None, list[PageAngle]]:
    """The live content angle called `title` (case and punctuation aside), or None; and all the live ones."""
    angles = page_angles(session)
    return match_angle(title, angles), angles


def _settings(session, rows: dict[str, ContentSetting] | None = None) -> ContentRules:
    rules = base_rules()
    for key, row in (_rows(session) if rows is None else rows).items():
        try:
            rules = rules.with_value(key, check_value(key, row.value))
        except RuleValueError as exc:  # a value saved before the allowed range changed: the default is used
            logger.warning("The content setting %s is no longer allowed (%s); using its default", key, exc)
    return rules


def load_rules(session) -> ContentRules:
    """The rules every post, fresh version, edit and check follows now."""
    notes = tuple(StyleNote(n.id, n.title, n.content) for n in style_notes(session))
    return replace(_settings(session), style_notes=notes)


def settings_block(session) -> str:
    """The content settings in one line, for the Assistant's snapshot (agent/context.py); its content-rule notes are
    in the notebook block."""
    return ("# Content settings (every post and edit follows them; change with change_content_setting)\n"
            + summary_line(_settings(session)))


def default_versions_per_post(session) -> int:
    return _settings(session).versions_per_post


def _audit(session, key: str, old: Any, new: Any, *, user_id: int | None, by_assistant: bool, reset: bool) -> None:
    details: dict[str, Any] = {
        "key": key,
        "label": SETTINGS[key].label,
        "old": value_text(key, old),
        "new": value_text(key, new),
        "reset": reset,
        "by": "assistant" if by_assistant else "person",
    }
    if SETTINGS[key].kind == "words":
        before, after = {normalize_phrase(w) for w in old}, {normalize_phrase(w) for w in new}
        details["added"] = [w for w in new if normalize_phrase(w) not in before]
        details["removed"] = [w for w in old if normalize_phrase(w) not in after]
    session.add(AuditLog(user_id=user_id, action=SETTING_CHANGED, entity_type="content_setting", entity_id=key,
                         details=details))


def proposed_value(rules: ContentRules, key: str, value: Any = None, *, add: list[str] | None = None,
                   remove: list[str] | None = None) -> Any:
    """The checked new value of `key`: a range may give only its fewest or its most (the other stays); the words we
    avoid may be given whole, or as words to add and to remove. Raises RuleValueError."""
    if key not in SETTINGS:
        return check_value(key, value)
    kind = SETTINGS[key].kind
    if kind == "range" and isinstance(value, dict):
        merged = {**rules.get(key), **{k: v for k, v in value.items() if k in ("min", "max") and v is not None}}
        if value.get("no_max") is True:  # an open most: no limit (caption_words)
            merged["max"] = None
        value = merged
    if kind == "words" and value is None:
        gone = {normalize_phrase(w) for w in remove or []}
        missing = [w for w in remove or [] if normalize_phrase(w) not in {normalize_phrase(x) for x in rules.avoided_words}]
        if missing:
            raise RuleValueError(f"{', '.join(repr(w) for w in missing)} is not in the words we avoid.")
        value = [w for w in rules.avoided_words if normalize_phrase(w) not in gone] + list(add or [])
    return check_value(key, value)


def set_setting(session, key: str, value: Any, *, user_id: int | None, by_assistant: bool = False) -> tuple[Any, Any]:
    """Save a setting (`value` checked by proposed_value first, or here). Returns (old, new) as ContentRules.get gives
    them; nothing is written when they are the same. A value equal to the default is saved as "no change"."""
    if not table_ready(session):
        raise RuleValueError(NO_TABLE)
    rows = _rows(session)
    current = _settings(session, rows)
    new = check_value(key, value)
    old = current.get(key)
    if new == old:
        return old, new
    row = rows.get(key)
    if new == base_rules().get(key):
        if row is not None:
            session.delete(row)
    else:
        if row is None:
            row = ContentSetting(key=key)
            session.add(row)
        row.value = new
        row.updated_by_id = user_id
    _audit(session, key, old, new, user_id=user_id, by_assistant=by_assistant, reset=False)
    session.flush()
    return old, new


def reset_setting(session, key: str, *, user_id: int | None, by_assistant: bool = False) -> tuple[Any, Any]:
    """Back to the default. Returns (old, new); nothing is written when it already is the default."""
    if key not in SETTINGS:
        raise RuleValueError(f"There is no content setting called {key!r}.")
    if not table_ready(session):
        raise RuleValueError(NO_TABLE)
    rows = _rows(session)
    old, new = _settings(session, rows).get(key), base_rules().get(key)
    row = rows.get(key)
    if row is None:
        return old, new
    session.delete(row)
    if old != new:
        _audit(session, key, old, new, user_id=user_id, by_assistant=by_assistant, reset=True)
    session.flush()
    return old, new


def rules_view(session) -> dict[str, Any]:
    """Everything the notebook's Content rules group shows."""
    rows = _rows(session)
    rules = _settings(session, rows)
    base = base_rules()
    names = {u.id: u.name for u in session.query(User).filter(User.id.in_(
        {r.updated_by_id for r in rows.values() if r.updated_by_id})).all()} if rows else {}
    settings = []
    for key, s in SETTINGS.items():
        row = rows.get(key)
        settings.append({
            "key": key,
            "label": s.label,
            "kind": s.kind,
            "unit": s.unit,
            "help": s.help,
            "allowed": allowed_text(key),
            "low": s.low,
            "high": s.high,
            "min_high": s.min_high,
            "gap": s.gap,
            "open_high": s.open_high,
            "value": rules.get(key),
            "value_text": value_text(key, rules.get(key)),
            "default": base.get(key),
            "default_text": value_text(key, base.get(key)),
            "changed": row is not None and rules.get(key) != base.get(key),
            "changed_by": names.get(row.updated_by_id) if row is not None and row.updated_by_id else None,
            "changed_at": row.updated_at.isoformat() if row is not None and row.updated_at else None,
        })
    notes = style_notes(session)
    return {
        "settings": settings,
        "fixed": [{"title": t, "text": x} for t, x in FIXED_RULES],
        "notes_count": len(notes),
        "notes_chars": sum(len(n.title) + len(n.content) for n in notes),
        "notes_max": STYLE_NOTES_MAX,
        "notes_long_chars": STYLE_NOTES_LONG_CHARS,
        "can_save": table_ready(session),
    }
