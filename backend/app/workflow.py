"""The review workflow in one place: what status a post is in, who may review it at each stage, and how a
scheduled time is read. Pure functions (no database, no clock unless passed in), so the rules are easy to test.

A post, per platform, moves through:

    Drafting -> Awaiting approval -> Marketing approval -> Director approval -> Ready to post -> Scheduled -> Posted

- Drafting:            no version chosen yet (also where a post lands when a reviewer sends it back with comments)
- Awaiting approval:   the creator chose a version and has not submitted it yet
- Marketing approval:  submitted; a Marketing reviewer is reviewing
- Director approval:   Marketing approved; the Director is reviewing
- Ready to post:       the Director approved; anyone can post it now or schedule it
- Scheduled / Posted:  a time was set / someone posted it on LinkedIn and confirmed

The app does not post to LinkedIn itself yet: "Posted" is only ever set by a person confirming they posted it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

DRAFTING = "Drafting"
AWAITING = "Awaiting approval"
MARKETING = "Marketing approval"
DIRECTOR = "Director approval"
READY = "Ready to post"
SCHEDULED = "Scheduled"
POSTED = "Posted"

BOARD_STATUSES = (DRAFTING, AWAITING, MARKETING, DIRECTOR)
POSTABLE_STATUSES = (READY, SCHEDULED)
CHOOSABLE_STATUSES = (DRAFTING, AWAITING)

STAGE_MARKETING = "marketing"
STAGE_DIRECTOR = "director"
STAGES = (STAGE_MARKETING, STAGE_DIRECTOR)

# Who may review at each stage. Admin can act at either so the flow is never stuck.
STAGE_ROLES: dict[str, tuple[str, ...]] = {
    STAGE_MARKETING: ("marketing_head", "admin"),
    STAGE_DIRECTOR: ("director", "admin"),
}

ROLES = ("user", "marketing_head", "director", "admin")


@dataclass(frozen=True)
class RequestInfo:
    """The part of an approval request that decides status. `status`: pending | approved | rejected."""

    stage: str
    status: str


def derive_status(
    *,
    posted: bool,
    scheduled: bool,
    director_approved: bool,
    any_chosen: bool,
    requests: list[RequestInfo],
) -> str:
    """The one definition of a post/platform's status, checked in this order."""
    if posted:
        return POSTED
    if director_approved:
        return SCHEDULED if scheduled else READY
    pending = {r.stage for r in requests if r.status == "pending"}
    if STAGE_DIRECTOR in pending:
        return DIRECTOR
    if STAGE_MARKETING in pending:
        return MARKETING
    if any_chosen:
        return AWAITING
    return DRAFTING


def changes_requested(status: str, requests_oldest_first: list[RequestInfo]) -> bool:
    """True while a post sits in Drafting because the latest review rejected it, so the creator is told to fix it."""
    if status != DRAFTING or not requests_oldest_first:
        return False
    return requests_oldest_first[-1].status == "rejected"


def stages_for_role(role: str) -> list[str]:
    """The review stages a user with this role can act on."""
    return [stage for stage, roles in STAGE_ROLES.items() if role in roles]


def next_stage(stage: str) -> str | None:
    """The stage after `stage`, or None when approving it means the post is approved."""
    return STAGE_DIRECTOR if stage == STAGE_MARKETING else None


def review_refusal(
    role: str, stage: str, user_id: int, owner_id: int | None, requested_by_id: int | None
) -> str | None:
    """None if this user may review at this stage, else the plain-sentence reason they may not.
    Nobody reviews a post they created or submitted, whatever their role."""
    if stage not in STAGE_ROLES:
        return "This request isn't waiting for a review."
    if role not in STAGE_ROLES[stage]:
        who = "Marketing Head" if stage == STAGE_MARKETING else "Director"
        return f"Only a {who} or an Admin can review at this stage."
    if user_id in (owner_id, requested_by_id):
        return "You can't review a post you created or submitted. Ask someone else to review it."
    return None


_SCHEDULE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M")


def parse_ist_schedule(text: str, now: datetime | None = None) -> datetime:
    """A time typed in IST ("2026-12-10 09:30") as a UTC datetime. ValueError (plain sentence) if it isn't
    a time or isn't in the future. The system stores UTC and shows IST."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    parsed: datetime | None = None
    for fmt in _SCHEDULE_FORMATS:
        try:
            parsed = datetime.strptime(cleaned, fmt)
            break
        except ValueError:
            continue
    if parsed is None:
        raise ValueError("Enter the time as a date and a time, for example 2026-12-10 09:30.")
    when = parsed.replace(tzinfo=IST).astimezone(timezone.utc)
    if when <= (now or datetime.now(timezone.utc)):
        raise ValueError("Pick a time in the future.")
    return when
