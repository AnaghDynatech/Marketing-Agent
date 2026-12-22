"""Publishing an approved post on LinkedIn from the app, and taking it off again: the Approved page's "Publish on
LinkedIn" (anyone signed in), the scheduler at a post's scheduled time (app/scheduler.py), and "Remove from LinkedIn"
(Marketing Head, Director and Admin: remove()).

publish() never posts the same post twice:
1. In one short transaction it locks the post's platform row, checks the post may be published, and records a
   post_attempts row in state Sending. While that attempt is Sending, a second press (or the scheduler) is refused.
2. Outside any transaction it talks to LinkedIn: upload the approved image, wait until LinkedIn has processed it, then
   create the post (app/linkedin.py).
3. In a second transaction it records the outcome:
   - posted:   LinkedIn created it. The post becomes Posted with its LinkedIn link; the owner is told.
   - rejected: LinkedIn refused, or the image step failed. Nothing was posted; it can be tried again.
   - unknown:  the request to create the post went out but no answer came back, so it may be on LinkedIn. It is not
               tried again until a person has looked: they either use Mark as posted with its link, or press Try
               again, which sends confirm_not_posted.
An attempt left in Sending for longer than SENDING_STALE_AFTER (the app stopped part-way) counts as unknown.

What is posted is the approved snapshot the Approved page shows (selected_content): its caption, hashtags and image.

remove() deletes the post on LinkedIn (when the app knows its ID: it published it, or the link pasted with Mark as
posted has one) and puts it back to Ready to post, so it can be published or scheduled again. For a post someone
posted by hand with no such ID, it only moves it back (app_only), and they delete it on LinkedIn themselves.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException

from app import linkedin
from app.db.models import AuditLog, PostAttempt, PostPlatform, SelectedContent, User
from app.db.session import get_session
from app.routers.content import _load_post_platform, _notify, _recompute_status, _topic_label
from app.storage import resolve_generated_image_path
from app.workflow import (
    ATTEMPT_POSTED,
    ATTEMPT_REJECTED,
    ATTEMPT_SENDING,
    ATTEMPT_UNKNOWN,
    POSTABLE_STATUSES,
    POSTED,
    attempt_state,
)

logger = logging.getLogger(__name__)

PLATFORM = "LinkedIn"

UNKNOWN_MESSAGE = ("LinkedIn didn't confirm the post, so it may or may not be on LinkedIn. Check the profile: if the "
                   "post is there, use Mark as posted with its link; if it isn't, press Try again.")
COPY_OF_REMOVED = ("LinkedIn still sees this as a copy of the post that was removed. Change the caption a little, or "
                   "try again later.")
NOT_REMOVABLE = ("The app can't delete this post on LinkedIn: it was posted by hand, so the app doesn't know which "
                 "post it is. Delete it on LinkedIn yourself, then move it back to Ready to post.")


class PublishRefused(Exception):
    """The post can't be published now (nothing was sent to LinkedIn). `message` is a plain sentence."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass(frozen=True)
class Outcome:
    state: str  # posted | rejected | unknown
    message: str
    post_url: str | None = None


@dataclass(frozen=True)
class Removal:
    state: str  # removed (deleted on LinkedIn too) | moved_back (only in the app)
    message: str


@dataclass(frozen=True)
class _Claim:
    attempt_id: int
    post_id: int
    post_platform_id: int
    title: str
    caption: str
    hashtags: list[str]
    image_path: Path
    alt_text: str


def _now() -> datetime:
    return datetime.now(timezone.utc)


def latest_attempt(session, post_platform_id: int) -> PostAttempt | None:
    return (
        session.query(PostAttempt)
        .filter_by(post_platform_id=post_platform_id)
        .order_by(PostAttempt.id.desc())
        .first()
    )


def _claim(post_id: int, confirm_not_posted: bool) -> _Claim:
    """Step 1: checks and the Sending attempt, in one transaction with the platform row locked."""
    with get_session() as session:
        try:
            post, platform, post_platform, versions = _load_post_platform(session, post_id, PLATFORM)
        except HTTPException as exc:
            raise PublishRefused(str(exc.detail), exc.status_code) from exc
        post_platform = (
            session.query(PostPlatform)
            .filter_by(id=post_platform.id)
            .populate_existing()
            .with_for_update()
            .one()
        )
        if post_platform.status == POSTED or post_platform.posted_at is not None:
            raise PublishRefused("This post is already posted.")
        if post_platform.status not in POSTABLE_STATUSES:
            raise PublishRefused("Only a post the Director has approved can be published.")

        approved = [v.version_number for v in versions if v.is_approved]
        selected = (
            session.query(SelectedContent)
            .filter(
                SelectedContent.post_id == post_id,
                SelectedContent.platform_id == platform.id,
                SelectedContent.version_number.in_(approved or [-1]),
            )
            .order_by(SelectedContent.id.desc())
            .first()
        )
        if selected is None:
            raise PublishRefused("This post has no approved version to publish.")
        if not selected.image_link:
            raise PublishRefused("The approved version has no image yet. Generate the image first.")
        image_path = resolve_generated_image_path(selected.image_link)
        if not image_path.is_file():
            raise PublishRefused("The approved image file is missing, so the post can't be published.")
        if len(linkedin.plain_text(selected.caption, selected.hashtags)) > linkedin.MAX_COMMENTARY_CHARS:
            raise PublishRefused(f"The caption and hashtags are longer than LinkedIn allows "
                                 f"({linkedin.MAX_COMMENTARY_CHARS:,} characters). Shorten the caption first.")

        last = latest_attempt(session, post_platform.id)
        last_state = attempt_state(last.state, last.attempted_at) if last else None
        if last_state == ATTEMPT_SENDING:
            raise PublishRefused("This post is being published on LinkedIn right now. Wait a minute, then refresh.")
        if last_state == ATTEMPT_UNKNOWN and not confirm_not_posted:
            raise PublishRefused("The last try may have posted it. Check LinkedIn: if the post is there, use Mark as "
                                 "posted with its link; if it isn't, press Try again.")

        attempt = PostAttempt(post_platform_id=post_platform.id, state=ATTEMPT_SENDING, attempted_at=_now())
        session.add(attempt)
        session.flush()
        topic = _topic_label(session, post).strip('"')
        return _Claim(
            attempt_id=attempt.id,
            post_id=post_id,
            post_platform_id=post_platform.id,
            title=topic,
            caption=selected.caption or "",
            hashtags=list(selected.hashtags or []),
            image_path=image_path,
            alt_text=(selected.image_text or "").strip() or topic,
        )


def _finish_posted(claim: _Claim, user_id: int | None, urn: str | None, *, confirm_not_posted: bool,
                   scheduled: bool, duplicate: bool = False) -> Outcome:
    """Step 3, success: the post is Posted with its LinkedIn link; the owner is told (and, at a scheduled time, whoever
    scheduled it)."""
    url = linkedin.post_url(urn) if urn else None
    with get_session() as session:
        attempt = session.get(PostAttempt, claim.attempt_id)
        attempt.state = ATTEMPT_POSTED
        attempt.response_code = 422 if duplicate else 201
        attempt.platform_post_id = urn or None
        post, platform, post_platform, versions = _load_post_platform(session, claim.post_id, PLATFORM)
        if post_platform.posted_at is None:  # someone may have marked it posted by hand meanwhile
            post_platform.posted_at = _now()
            post_platform.posted_by_id = user_id
            post_platform.post_url = url
        post_platform.platform_post_id = urn or None
        session.flush()
        _recompute_status(session, post, platform, versions)
        who = session.get(User, user_id) if user_id else None
        if scheduled:
            _notify(session, [user_id, post.owner_id], "post_posted",
                    f"{_topic_label(session, post)} was posted on LinkedIn at its scheduled time.", claim.post_id)
        elif post.owner_id and post.owner_id != user_id:
            by = f"{who.name} published" if who else "The app published"
            _notify(session, [post.owner_id], "post_posted", f"{by} {_topic_label(session, post)} on LinkedIn.",
                    claim.post_id)
        session.add(
            AuditLog(
                user_id=user_id,
                action="publish_post",
                entity_type="post",
                entity_id=str(claim.post_id),
                details={"title": claim.title, "platform": PLATFORM, "post_url": url, "platform_post_id": urn or None,
                         "attempt_id": claim.attempt_id, "confirm_not_posted": confirm_not_posted,
                         "scheduled": scheduled, "already_on_linkedin": duplicate},
            )
        )
    message = "It was already on LinkedIn, so it's now marked as posted." if duplicate else "Posted on LinkedIn."
    return Outcome("posted", message, url)


def _finish_failed(claim: _Claim, user_id: int | None, state: str, error: linkedin.LinkedInError, step: str, *,
                   confirm_not_posted: bool, scheduled: bool) -> Outcome:
    """Step 3, rejected or unknown: the attempt records why; the post itself is unchanged."""
    with get_session() as session:
        attempt = session.get(PostAttempt, claim.attempt_id)
        attempt.state = state
        attempt.response_code = error.status
        attempt.error_type = (error.code or step)[:100]
        session.add(
            AuditLog(
                user_id=user_id,
                action="publish_post_unknown" if state == ATTEMPT_UNKNOWN else "publish_post_failed",
                entity_type="post",
                entity_id=str(claim.post_id),
                details={"title": claim.title, "platform": PLATFORM, "attempt_id": claim.attempt_id, "step": step,
                         "status": error.status, "code": error.code, "message": error.message,
                         "confirm_not_posted": confirm_not_posted, "scheduled": scheduled},
            )
        )
    if state == ATTEMPT_UNKNOWN:
        return Outcome("unknown", UNKNOWN_MESSAGE)
    return Outcome("rejected", error.message)


def _was_removed(claim: _Claim, urn: str) -> bool:
    """Whether `urn` is a post of this one that the app deleted on LinkedIn (Remove from LinkedIn). LinkedIn may call a
    new post a copy of it, which must not mark the post as posted with a dead link."""
    with get_session() as session:
        removals = session.query(AuditLog.details).filter_by(
            action="remove_from_linkedin", entity_type="post", entity_id=str(claim.post_id)
        )
        return any((details or {}).get("deleted_urn") == urn for (details,) in removals)


def publish(post_id: int, user_id: int | None, *, confirm_not_posted: bool = False, scheduled: bool = False) -> Outcome:
    """Publishes the post's approved version on LinkedIn now, as the profile or page in backend/.env. `scheduled`: the
    scheduler is publishing it at its scheduled time, for `user_id`, who scheduled it.
    PublishRefused (nothing sent) when it can't; otherwise the outcome, which is also recorded."""
    settings = linkedin.linkedin_settings()
    state = linkedin.status()
    if settings is None or not state["can_post"]:
        raise PublishRefused(state.get("message") or "LinkedIn isn't ready to post.")

    claim = _claim(post_id, confirm_not_posted)
    finish = {"confirm_not_posted": confirm_not_posted, "scheduled": scheduled}
    step = "image"
    text = linkedin.commentary(claim.caption, claim.hashtags)
    try:
        author = settings.organization_urn if settings.posts_to_page else linkedin.cached_profile(settings).urn
        image_urn = linkedin.upload_image(settings, author, claim.image_path.read_bytes())
        step = "post"
        urn = linkedin.create_post(settings, author, text, image_urn, claim.alt_text)
    except linkedin.AlreadyPosted as exc:
        if exc.urn and _was_removed(claim, exc.urn):
            error = linkedin.LinkedInError(COPY_OF_REMOVED, exc.status, "DUPLICATE_OF_REMOVED")
            return _finish_failed(claim, user_id, ATTEMPT_REJECTED, error, step, **finish)
        return _finish_posted(claim, user_id, exc.urn, duplicate=True, **finish)
    except linkedin.PostMaybeSent as exc:
        found = linkedin.find_recent_post(settings, text)
        if found:
            return _finish_posted(claim, user_id, found, **finish)
        return _finish_failed(claim, user_id, ATTEMPT_UNKNOWN, exc, step, **finish)
    except linkedin.LinkedInError as exc:
        if exc.status == 401:
            linkedin.clear_cache()  # the Admin card and the Approved page then show the token's real state
        return _finish_failed(claim, user_id, ATTEMPT_REJECTED, exc, step, **finish)
    except Exception:  # a bug or a file problem; once the create call has started, the post may exist
        logger.exception("Publishing post %s on LinkedIn failed at the %s step", post_id, step)
        error = linkedin.LinkedInError("Something went wrong while publishing. Please try again.", None, "app_error")
        state_after = ATTEMPT_UNKNOWN if step == "post" else ATTEMPT_REJECTED
        return _finish_failed(claim, user_id, state_after, error, step, **finish)
    return _finish_posted(claim, user_id, urn or None, **finish)


def remove(post_id: int, user_id: int, *, app_only: bool = False) -> Removal:
    """Takes a posted post off LinkedIn and puts it back to Ready to post, its schedule cleared, so it can be published
    or scheduled again (Marketing Head, Director, Admin; the router checks the role). `app_only`: the post was posted
    by hand and the app knows no ID to delete it by, so only move it back. PublishRefused when it can't; nothing
    changes then, also when LinkedIn refuses the delete."""
    with get_session() as session:
        try:
            _post, _platform, post_platform, _versions = _load_post_platform(session, post_id, PLATFORM)
        except HTTPException as exc:
            raise PublishRefused(str(exc.detail), exc.status_code) from exc
        if post_platform.posted_at is None:
            raise PublishRefused("This post isn't marked as posted, so there's nothing to remove.")
        known_id, link = post_platform.platform_post_id, post_platform.post_url

    urn = linkedin.deletable_urn(known_id, link)
    if urn is None and not app_only:
        raise PublishRefused(NOT_REMOVABLE)
    if urn is not None:
        try:
            linkedin.delete_published(known_id, link)  # outside any transaction: no row stays locked while it waits
        except linkedin.LinkedInError as exc:
            raise PublishRefused(exc.message, 502) from exc

    with get_session() as session:
        post, platform, post_platform, versions = _load_post_platform(session, post_id, PLATFORM)
        post_platform = (
            session.query(PostPlatform).filter_by(id=post_platform.id).populate_existing().with_for_update().one()
        )
        label = _topic_label(session, post)
        if urn is not None:
            done = Removal("removed", "Removed from LinkedIn. It's back in Ready to post.")
        else:
            done = Removal("moved_back", "Moved back to Ready to post. Delete it on LinkedIn yourself if it's still "
                                         "there.")
        if post_platform.posted_at is None:  # someone else took it back meanwhile
            return done
        posted_by_id = post_platform.posted_by_id
        post_platform.posted_at = None
        post_platform.posted_by_id = None
        post_platform.post_url = None
        post_platform.platform_post_id = None
        # The old time is over: without this the post would show as Scheduled for a time in the past.
        post_platform.scheduled_for = None
        post_platform.scheduled_by_id = None
        post_platform.due_notified_at = None
        session.flush()
        _recompute_status(session, post, platform, versions)
        who = session.get(User, user_id)
        name = who.name if who else "Someone"
        if urn is not None:
            message = f"{name} removed {label} from LinkedIn. It's back in Ready to post."
        else:
            message = (f"{name} moved {label} back to Ready to post. It was posted by hand, so it has to be deleted "
                       "on LinkedIn by hand.")
        _notify(session, [u for u in (post.owner_id, posted_by_id) if u != user_id], "post_removed", message, post_id)
        session.add(
            AuditLog(
                user_id=user_id,
                action="remove_from_linkedin",
                entity_type="post",
                entity_id=str(post_id),
                details={"title": label.strip('"'), "platform": PLATFORM, "post_url": link,
                         "platform_post_id": known_id, "deleted_urn": urn, "removed_on_linkedin": urn is not None},
            )
        )
        return done
