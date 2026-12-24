"""The content rules in the Assistant's notebook (app/content_rules.py), for anyone signed in (24 Dec 2026):

- GET /content/rules: every setting (its value, default, allowed range, who changed it last and when), the rules
  fixed in the app, and how many content-rule notes are live (the notes themselves come from GET /assistant/notes);
- PUT /content/rules/{key}: change a setting (400 when the value is outside what is allowed, saying what is);
- DELETE /content/rules/{key}: back to its default.
Every change writes an audit_log row, listed in the Activity log.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import content_rules
from app.auth import CurrentUser, get_current_user
from app.db.session import get_session
from content_agent.rules import AVOIDED_WORD_MAX_CHARS, AVOIDED_WORDS_MAX, RuleValueError

router = APIRouter(prefix="/content/rules", tags=["content-rules"])


class SettingChange(BaseModel):
    """A range as {"min", "max"} (either may be left out), a number, or the whole list of words we avoid; for the words,
    `add` and `remove` instead of `value`."""

    value: Any = None
    add: list[str] | None = Field(default=None, max_length=AVOIDED_WORDS_MAX)
    remove: list[str] | None = Field(default=None, max_length=AVOIDED_WORDS_MAX)


@router.get("")
def get_rules(user: CurrentUser = Depends(get_current_user)) -> dict:
    with get_session() as s:
        return content_rules.rules_view(s)


@router.put("/{key}")
def change_rule(key: str, body: SettingChange, user: CurrentUser = Depends(get_current_user)) -> dict:
    for word in [*(body.add or []), *(body.remove or [])]:
        if len(word) > AVOIDED_WORD_MAX_CHARS * 2:
            raise HTTPException(status_code=400, detail=f"Keep each word or phrase to {AVOIDED_WORD_MAX_CHARS} characters.")
    try:
        with get_session() as s:
            value = content_rules.proposed_value(
                content_rules.load_rules(s), key, body.value, add=body.add, remove=body.remove
            )
            content_rules.set_setting(s, key, value, user_id=user.id)
            return content_rules.rules_view(s)
    except RuleValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.delete("/{key}")
def reset_rule(key: str, user: CurrentUser = Depends(get_current_user)) -> dict:
    try:
        with get_session() as s:
            content_rules.reset_setting(s, key, user_id=user.id)
            return content_rules.rules_view(s)
    except RuleValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
