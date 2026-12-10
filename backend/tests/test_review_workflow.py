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


# ---- Each version is reviewed on its own

from types import SimpleNamespace  # noqa: E402

from app.workflow import another_version_approved, version_label, version_status  # noqa: E402


def vstatus(**overrides):
    base = dict(approved=False, platform_status="Drafting", chosen=False, pending_stage=None)
    base.update(overrides)
    return version_status(**base)


def test_a_version_moves_through_review_on_its_own():
    assert vstatus() == "Drafting"
    assert vstatus(chosen=True) == "Awaiting approval"
    assert vstatus(chosen=True, pending_stage="marketing") == "Marketing approval"
    assert vstatus(chosen=True, pending_stage="director") == "Director approval"


def test_an_approved_version_shares_the_posts_ready_scheduled_or_posted():
    assert vstatus(approved=True, chosen=True, platform_status="Ready to post") == "Ready to post"
    assert vstatus(approved=True, chosen=True, platform_status="Scheduled") == "Scheduled"
    assert vstatus(approved=True, chosen=True, platform_status="Posted") == "Posted"
    # The post's status can lag behind in the same request; an approved version is at least ready to post.
    assert vstatus(approved=True, chosen=True, platform_status="Director approval") == "Ready to post"


def test_two_versions_of_one_post_can_be_in_different_stages():
    v1 = vstatus(chosen=True, pending_stage="director")
    v2 = vstatus(chosen=True)
    assert (v1, v2) == ("Director approval", "Awaiting approval")
    # The post itself shows the furthest one.
    requests = [RequestInfo("marketing", "approved"), RequestInfo("director", "pending")]
    assert status(any_chosen=True, requests=requests) == "Director approval"


def test_a_version_is_named_topic_and_number():
    assert version_label("Enterprise Voice Agents with Microsoft Foundry", 2) == "Enterprise Voice Agents with Microsoft Foundry V2"
    assert version_label(None, 1) == "Untitled post V1"


def test_while_one_version_is_approved_no_other_can_go_further():
    assert another_version_approved([], 2) is None
    assert another_version_approved([2], 2) is None  # its own approval is not "another"
    reason = another_version_approved([3, 1], 2)
    assert reason == "Version 1 of this post is already approved, and for now a post can have only one approved version."


def test_a_version_sent_back_is_in_drafting_with_changes_requested_and_others_keep_theirs():
    from app.routers.content import _review_state, _review_versions

    def version(n, chosen=False, approved=False):
        return SimpleNamespace(version_number=n, is_chosen=chosen, is_approved=approved)

    def request(n, stage, status_, note=None):
        return SimpleNamespace(version_number=n, stage=stage, status=status_, review_note=note, reviewed_by_id=None, reviewed_at=None)

    versions = [version(1), version(2, chosen=True), version(3, chosen=True), version(4)]
    requests = [
        request(1, "marketing", "rejected", "Shorten the hook."),  # V1 was sent back
        request(2, "marketing", "approved"),
        request(2, "director", "pending"),  # V2 is with the Director
        # V3 is requested, not submitted; V4 was never requested
    ]
    state = _review_state(versions, requests, "Director approval")
    assert {n: s["status"] for n, s in state.items()} == {
        1: "Drafting", 2: "Director approval", 3: "Awaiting approval", 4: "Drafting",
    }
    assert state[1]["sent_back"].review_note == "Shorten the hook." and state[4]["sent_back"] is None
    assert state[2]["review_stage"] == "director" and state[3]["review_stage"] is None
    # The board gets one card per version in review, oldest version first.
    assert _review_versions(versions, requests, "Director approval") == [
        {"version_number": 2, "status": "Director approval"},
        {"version_number": 3, "status": "Awaiting approval"},
    ]


def test_a_version_sent_back_and_requested_again_is_no_longer_marked_sent_back():
    from app.routers.content import _review_state

    v = SimpleNamespace(version_number=1, is_chosen=True, is_approved=False)
    rejected = SimpleNamespace(version_number=1, stage="marketing", status="rejected", review_note="x", reviewed_by_id=None, reviewed_at=None)
    state = _review_state([v], [rejected], "Awaiting approval")
    assert state[1] == {"status": "Awaiting approval", "review_stage": None, "sent_back": None}
