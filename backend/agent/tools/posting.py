"""What posting a post (agent/tools/posts.py) and posting a video (agent/tools/videos.py) on LinkedIn share: the time a
person asks for, and the words that say when and on which account something is posted."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from agent.outcome import ToolOutcome
from app.workflow import IST, parse_ist_schedule

TIME_IST = {
    "type": "string",
    "description": "When to post it, in India time, as YYYY-MM-DD HH:MM (24 hours). Only a day and a time the "
                   "person said ('tomorrow at 10 am'); never your own choice",
}


def ist(when: datetime) -> str:
    if when.tzinfo is None:  # SQLite hands back naive datetimes; the app stores UTC
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(IST).strftime("%A, %d %b %Y at %H:%M IST")


def account(status: dict[str, Any]) -> str:
    """The LinkedIn account the app posts on, from linkedin.status()."""
    if status.get("target") == "page":
        return "the company page"
    return f"{status['author_name']}'s profile" if status.get("author_name") else "the LinkedIn account set up in the app"


def asked_time(a: dict[str, Any]) -> datetime | ToolOutcome:
    """The time in the call's time_ist, or what to tell the model: ask the person, or it can't be that time."""
    asked = " ".join(str(a.get("time_ist") or "").split())
    now = f"It is {ist(datetime.now(timezone.utc))} now."
    if not asked:
        return ToolOutcome.text(
            f"Not scheduled yet: ask the person for the day and the time (India time), then call this again. {now}",
            summary="Asking when to post it",
        )
    try:
        return parse_ist_schedule(asked)
    except ValueError as e:
        return ToolOutcome.error(f"Not scheduled: {e} {now} Ask the person for another time.")


def at_that_time(status: dict[str, Any]) -> tuple[str, str | None]:
    """What happens at the scheduled time, and a warning when the app can't post now."""
    if not status["configured"]:
        return "LinkedIn isn't set up in the app, so you get a reminder at that time to post it by hand", None
    how = f"At that time the app posts it by itself on {account(status)}, where everyone can see it"
    if status["can_post"]:
        return how, None
    return how, (f"The app can't post on LinkedIn right now: {status.get('message') or ''} If that isn't fixed by then, "
                 "you get a reminder to post it by hand.")
