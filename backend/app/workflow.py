"""The review workflow in one place: what status a post and each of its versions is in, who may review it at each
stage, and how a scheduled time is read. Pure functions (no database, no clock unless passed in), so the rules are easy
to test.

Each version goes through review on its own: several versions of one post can be requested and reviewed side by side,
and each has its own card on the Content board, named "<topic> V2" (version_label). For now a post keeps at most one
approved version per platform (what should happen when several are approved is still to be decided), so while one is
approved no other version can be requested or approved; a reviewer can still send it back.

A version, and the post per platform (its furthest version), moves through:

    Drafting -> Awaiting approval -> Marketing approval -> Director approval -> Ready to post -> Scheduled -> Posted

- Drafting:            not requested for approval yet (also where a version lands when a reviewer sends it back)
- Awaiting approval:   requested for approval and not submitted yet
- Marketing approval:  submitted; a Marketing reviewer is reviewing
- Director approval:   Marketing approved; the Director is reviewing
- Ready to post:       the Director approved; anyone can post it now or schedule it
- Scheduled / Posted:  a time was set / someone posted it on LinkedIn and confirmed

"Posted" is set by a person confirming they posted it (Mark as posted), or by the app when it published the post on
LinkedIn itself (app/linkedin_posting.py). Each time the app publishes, a post_attempts row records how it went:
Sending -> Posted | Rejected | Unknown (attempt_state).
"""
from __future__ import annotations

import re
from collections.abc import Iterable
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
REVIEW_STATUSES = (AWAITING, MARKETING, DIRECTOR)  # a version in one of these has its own card on the board
POSTABLE_STATUSES = (READY, SCHEDULED)
APPROVED_STATUSES = (READY, SCHEDULED, POSTED)

STAGE_MARKETING = "marketing"
STAGE_DIRECTOR = "director"
STAGES = (STAGE_MARKETING, STAGE_DIRECTOR)

# Who may review at each stage. Admin can act at either so the flow is never stuck.
STAGE_ROLES: dict[str, tuple[str, ...]] = {
    STAGE_MARKETING: ("marketing_head", "admin"),
    STAGE_DIRECTOR: ("director", "admin"),
}

ROLES = ("user", "marketing_head", "director", "admin")

# Anyone signed in can publish an approved post or video on LinkedIn from the app, or schedule it to post by itself
# (the user's choice, 22 Dec 2026). Only these roles can take something off LinkedIn again (Remove from LinkedIn), or
# delete in the app something that is on LinkedIn.
LINKEDIN_REMOVE_ROLES = ("marketing_head", "director", "admin")

# A publish attempt (post_attempts.state). Sending: the app is talking to LinkedIn now. Posted: LinkedIn created the
# post. Rejected: LinkedIn refused, nothing was posted, it can be tried again. Unknown: the request went out but no
# answer came back, so the post may be on LinkedIn; a person checks before it is tried again.
ATTEMPT_SENDING = "Sending"
ATTEMPT_POSTED = "Posted"
ATTEMPT_REJECTED = "Rejected"
ATTEMPT_UNKNOWN = "Unknown"
SENDING_STALE_AFTER = timedelta(minutes=5)  # publishing takes about a minute at most; longer means the app stopped
# A video uploads in the background and LinkedIn then processes it (minutes for a long one): a Sending try of a video
# counts as stopped only after this long (app/linkedin_video_posting.py).
VIDEO_SENDING_STALE_AFTER = timedelta(minutes=20)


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


def version_status(*, approved: bool, platform_status: str, chosen: bool, pending_stage: str | None) -> str:
    """Where one version is. An approved version shares the post's Ready to post / Scheduled / Posted (the post has
    one approved version per platform for now); otherwise its own open review decides, then whether it was requested."""
    if approved:
        return platform_status if platform_status in APPROVED_STATUSES else READY
    if pending_stage == STAGE_DIRECTOR:
        return DIRECTOR
    if pending_stage == STAGE_MARKETING:
        return MARKETING
    return AWAITING if chosen else DRAFTING


def version_label(topic_name: str | None, version_number: int) -> str:
    """How a version is named on the board and in notifications: "<topic> V2"."""
    return f"{topic_name or 'Untitled post'} V{version_number}"


def another_version_approved(approved_versions: Iterable[int], version_number: int) -> str | None:
    """None, or the plain-sentence reason this version can't be requested or approved: another version of the post is
    already approved, and for now a post keeps one approved version per platform."""
    others = sorted(n for n in approved_versions if n != version_number)
    if not others:
        return None
    return f"Version {others[0]} of this post is already approved, and for now a post can have only one approved version."


def changes_requested(status: str, requests_oldest_first: list[RequestInfo]) -> bool:
    """True while a post (or a version, given only its own requests) sits in Drafting because the latest review
    rejected it, so the creator is told to fix it."""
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
    role: str,
    stage: str,
    user_id: int,
    owner_id: int | None,
    requested_by_id: int | None,
    own: str = "a post you created or submitted",
) -> str | None:
    """None if this user may review at this stage, else the plain-sentence reason they may not.
    Nobody reviews a post they created or submitted, whatever their role (nor a saved video they saved or sent for
    approval: `own` names the thing in that sentence)."""
    if stage not in STAGE_ROLES:
        return "This request isn't waiting for a review."
    if role not in STAGE_ROLES[stage]:
        who = "Marketing Head" if stage == STAGE_MARKETING else "Director"
        return f"Only a {who} or an Admin can review at this stage."
    if user_id in (owner_id, requested_by_id):
        return f"You can't review {own}. Ask someone else to review it."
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


def attempt_state(state: str | None, attempted_at: datetime | None, now: datetime | None = None,
                  stale_after: timedelta = SENDING_STALE_AFTER) -> str | None:
    """A publish attempt's state as people should see it. A Sending attempt older than `stale_after`
    (SENDING_STALE_AFTER for a post) counts as Unknown: the app stopped part-way (a restart), so it can't tell whether
    the post went out."""
    if state != ATTEMPT_SENDING:
        return state
    if attempted_at is None:
        return ATTEMPT_UNKNOWN
    if attempted_at.tzinfo is None:  # SQLite hands back naive datetimes; the app stores UTC
        attempted_at = attempted_at.replace(tzinfo=timezone.utc)
    if (now or datetime.now(timezone.utc)) - attempted_at > stale_after:
        return ATTEMPT_UNKNOWN
    return ATTEMPT_SENDING
