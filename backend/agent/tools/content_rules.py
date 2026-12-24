"""change_content_setting: the Assistant changes a content setting (app/content_rules.py) for the person in the chat,
after a "Go ahead?" card. Anyone signed in may (24 Dec 2026). Style notes are notebook notes of the kind
content_rule (save_note / update_note); the rules fixed in the app can't be changed here."""
from __future__ import annotations

from typing import Any

from agent import store
from agent.outcome import ToolOutcome
from agent.tools.registry import STR_LIST, ConfirmPreview, ToolContext, obj, register
from app.content_rules import NO_TABLE, load_rules, proposed_value, reset_setting, set_setting, table_ready
from content_agent.rules import SETTINGS, RuleValueError, normalize_phrase, value_text

APPLIES = ("Applies to new posts, fresh versions and edits from now on, for everyone. Posts already written stay as they "
           "are.")


def _label(a: dict[str, Any]) -> str:
    s = SETTINGS.get(str(a.get("key")))
    return s.label if s else "a content setting"


def _proposal(a: dict[str, Any]) -> tuple[Any, Any] | ToolOutcome:
    """(the value now, the value asked for), checked; or an error the model can act on."""
    key = a["key"]
    with store.get_session() as s:
        if not table_ready(s):
            return ToolOutcome.error(f"{NO_TABLE} Tell the person the setting can't be changed until a developer "
                                     "creates that table.")
        rules = load_rules(s)
        base = None
        if a.get("reset"):
            from app.content_rules import base_rules

            base = base_rules().get(key)
    if a.get("reset"):
        return rules.get(key), base
    kind = SETTINGS[key].kind
    if kind == "range":
        if a.get("min") is None and a.get("max") is None and not a.get("no_max"):
            return ToolOutcome.error(f"Give min, max or both for {SETTINGS[key].label}.")
        value: Any = {"min": a.get("min"), "max": a.get("max"), **({"no_max": True} if a.get("no_max") else {})}
    elif kind == "number":
        if a.get("value") is None:
            return ToolOutcome.error(f"Give value for {SETTINGS[key].label}.")
        value = a.get("value")
    else:
        if not a.get("add") and not a.get("remove"):
            return ToolOutcome.error("Give the words or phrases to add or to remove.")
        value = None
    try:
        new = proposed_value(rules, key, value, add=a.get("add"), remove=a.get("remove"))
    except RuleValueError as e:
        return ToolOutcome.error(f"{e} Tell the person what is allowed.")
    return rules.get(key), new


def _change_lines(key: str, old: Any, new: Any) -> list[str]:
    label = SETTINGS[key].label
    if SETTINGS[key].kind != "words":
        return [f"{label}: {value_text(key, old)} → {value_text(key, new)}"]
    before, after = {normalize_phrase(w) for w in old}, {normalize_phrase(w) for w in new}
    added = [w for w in new if normalize_phrase(w) not in before]
    removed = [w for w in old if normalize_phrase(w) not in after]
    lines = []
    if added:
        lines.append(f"{label}, add: " + ", ".join(f"“{w}”" for w in added))
    if removed:
        lines.append(f"{label}, remove: " + ", ".join(f"“{w}”" for w in removed))
    return lines or [f"{label}: back to the default list"]


def _preview(ctx: ToolContext, a: dict[str, Any]) -> ConfirmPreview | ToolOutcome:
    got = _proposal(a)
    if isinstance(got, ToolOutcome):
        return got
    old, new = got
    if old == new:
        return ToolOutcome.text(f"{SETTINGS[a['key']].label} already is {value_text(a['key'], old)}; nothing to "
                                "change. Tell the person.", summary="No change")
    return ConfirmPreview(title="Change a content rule?", lines=[*_change_lines(a["key"], old, new), APPLIES])


@register(
    "change_content_setting",
    "Change one of the content settings every post and edit follows: caption_words (the fewest words of a caption, "
    "and the most if there is one: no_max true removes the most), hook_words (the first line at most), caption_paragraphs, hashtags, items_asked (items in each one-pager "
    "section), versions_per_post (versions a new post gets) or avoided_words (words no post may use: add or remove). "
    "Use it when someone says how posts should be from now on and it is one of these; a request about tone or wording "
    "is a content-rule note instead (save_note, kind content_rule). Ranges take min and/or max; numbers take value; "
    "reset=true goes back to the default. The person sees a Go ahead card first. Anyone may change these.",
    obj(
        {
            "key": {"type": "string", "enum": list(SETTINGS)},
            "min": {"type": "integer", "description": "A range's fewest (caption_words, caption_paragraphs, hashtags, "
                                                      "items_asked)"},
            "max": {"type": "integer", "description": "A range's most"},
            "no_max": {"type": "boolean", "description": "caption_words only: true removes the most (no upper limit)"},
            "value": {"type": "integer", "description": "hook_words or versions_per_post"},
            "add": {**STR_LIST, "description": "avoided_words: words or phrases to add"},
            "remove": {**STR_LIST, "description": "avoided_words: words or phrases to remove"},
            "reset": {"type": "boolean", "description": "true: back to the default"},
        },
        ["key"],
    ),
    label=lambda a: f"Changing a content rule: {_label(a)}",
    confirm=_preview,
)
def t_change_content_setting(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    got = _proposal(a)
    if isinstance(got, ToolOutcome):
        return got
    key = a["key"]
    try:
        with store.get_session() as s:
            if a.get("reset"):
                old, new = reset_setting(s, key, user_id=ctx.user_id, by_assistant=True)
            else:
                old, new = set_setting(s, key, got[1], user_id=ctx.user_id, by_assistant=True)
    except RuleValueError as e:
        return ToolOutcome.error(str(e))
    if old == new:
        return ToolOutcome.text(f"{SETTINGS[key].label} already is {value_text(key, old)}; nothing changed.",
                                summary="No change")
    ctx.emit("notebook_updated", setting=key)
    changed = "; ".join(_change_lines(key, old, new))
    return ToolOutcome.text(
        f"Changed {changed}. It applies to new posts, fresh versions and edits from now on, for everyone; versions "
        "already written stay as they are. Tell the person.",
        summary=f"Changed: {SETTINGS[key].label}",
    )
