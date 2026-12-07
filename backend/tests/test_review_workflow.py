"""Unit tests for app.workflow - pure rules, no database and no API calls.

Pins the review flow the architecture describes: Drafting -> Awaiting approval -> Marketing approval ->
Director approval -> Ready to post, who may review at each stage, that nobody reviews their own post, and
that a schedule typed in IST is stored in UTC and refused when it is in the past.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.workflow import (
    RequestInfo,
    changes_requested,
    derive_status,
    next_stage,
    parse_ist_schedule,
    review_refusal,
    stages_for_role,
)


def status(**overrides):
    base = dict(posted=False, scheduled=False, director_approved=False, any_chosen=False, requests=[])
    base.update(overrides)
    return derive_status(**base)


def test_nothing_chosen_is_drafting():
    assert status() == "Drafting"


def test_a_chosen_version_not_yet_submitted_is_awaiting_approval():
    assert status(any_chosen=True) == "Awaiting approval"


def test_a_pending_marketing_request_is_marketing_approval():
    assert status(any_chosen=True, requests=[RequestInfo("marketing", "pending")]) == "Marketing approval"


def test_marketing_approved_and_director_pending_is_director_approval():
    requests = [RequestInfo("marketing", "approved"), RequestInfo("director", "pending")]
    assert status(any_chosen=True, requests=requests) == "Director approval"


def test_director_approval_makes_it_ready_then_scheduled_then_posted():
    assert status(any_chosen=True, director_approved=True) == "Ready to post"
    assert status(any_chosen=True, director_approved=True, scheduled=True) == "Scheduled"
    assert status(any_chosen=True, director_approved=True, scheduled=True, posted=True) == "Posted"


def test_posted_wins_over_everything():
    assert status(posted=True) == "Posted"


def test_a_rejected_post_is_back_in_drafting_with_changes_requested():
    requests = [RequestInfo("marketing", "approved"), RequestInfo("director", "rejected")]
    s = status(any_chosen=False, requests=requests)
    assert s == "Drafting"
    assert changes_requested(s, requests) is True


def test_changes_requested_clears_once_a_new_submission_exists():
    requests = [RequestInfo("marketing", "rejected"), RequestInfo("marketing", "pending")]
    assert changes_requested(status(any_chosen=True, requests=requests), requests) is False
    assert changes_requested("Drafting", []) is False


def test_each_stage_is_open_to_its_role_and_to_admin_only():
    assert stages_for_role("marketing_head") == ["marketing"]
    assert stages_for_role("director") == ["director"]
    assert stages_for_role("admin") == ["marketing", "director"]
    assert stages_for_role("user") == []


def test_next_stage_after_marketing_is_director_then_done():
    assert next_stage("marketing") == "director"
    assert next_stage("director") is None


@pytest.mark.parametrize(
    "role, stage, ok",
    [
        ("marketing_head", "marketing", True),
        ("admin", "marketing", True),
        ("director", "marketing", False),
        ("user", "marketing", False),
        ("director", "director", True),
        ("admin", "director", True),
        ("marketing_head", "director", False),
    ],
)
def test_who_may_review_at_each_stage(role, stage, ok):
    refusal = review_refusal(role, stage, user_id=7, owner_id=1, requested_by_id=1)
    assert (refusal is None) is ok


def test_nobody_reviews_their_own_post_even_an_admin():
    assert review_refusal("admin", "marketing", 5, owner_id=5, requested_by_id=9) is not None  # owner
    assert review_refusal("admin", "director", 5, owner_id=1, requested_by_id=5) is not None  # submitter
    assert review_refusal("admin", "director", 5, owner_id=1, requested_by_id=2) is None


def test_unknown_stage_is_refused():
    assert review_refusal("admin", "legal", 1, 2, 3) is not None


NOW = datetime(2026, 12, 7, 6, 0, tzinfo=timezone.utc)  # 11:30 IST


def test_schedule_typed_in_ist_is_stored_in_utc():
    when = parse_ist_schedule("2026-12-10 09:30", now=NOW)
    assert when == datetime(2026, 12, 10, 4, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("text", ["2026-12-10T09:30", "2026-12-10 09:30:00", "  2026-12-10   09:30 "])
def test_schedule_accepts_common_formats(text):
    assert parse_ist_schedule(text, now=NOW).hour == 4


def test_schedule_in_the_past_is_refused():
    with pytest.raises(ValueError, match="future"):
        parse_ist_schedule("2026-12-07 11:00", now=NOW)  # 11:00 IST is before 11:30 IST


def test_schedule_that_is_not_a_time_is_refused():
    with pytest.raises(ValueError, match="date and a time"):
        parse_ist_schedule("tomorrow morning", now=NOW)


def test_due_reminder_names_the_post_and_shows_ist():
    from app.scheduler import due_message

    msg = due_message("Voice agents SDK", "LinkedIn", datetime(2026, 12, 10, 4, 0, tzinfo=timezone.utc))
    assert msg == '"Voice agents SDK" is due on LinkedIn. It was scheduled for 10 Dec 2026, 09:30 IST.'
    assert due_message(None, "LinkedIn", datetime(2026, 12, 10, 4, 0, tzinfo=timezone.utc)).startswith("A scheduled post")
