"""Posting a saved video on LinkedIn from the app, and taking it off again: "Publish on LinkedIn" in a saved video's
Post on LinkedIn dialog (anyone signed in, once the Director approved its caption), the scheduler at the video's
scheduled time (app/scheduler.py), and "Remove from LinkedIn" (Marketing Head, Director and Admin: remove()).

As for posts (app/linkedin_posting.py), a video is never posted twice:
1. start() locks the saved video's row in one short transaction, checks it may be posted, and records a
   video_post_attempts row in state Sending. While that try is Sending, another press (or the scheduler) is refused.
2. The upload runs in a background thread, because sending the MP4 and LinkedIn's processing take minutes: longer
   than a browser request should wait. The dialog checks back every few seconds; the try's `step` says how far it is
   (upload, processing, post).
3. The thread records how it ended:
   - posted:   LinkedIn created the post. The video is Posted with its LinkedIn link.
   - rejected: LinkedIn refused, or the upload failed. Nothing was posted; it can be tried again.
   - unknown:  the request to create the post went out but no answer came back, so it may be on LinkedIn. It is not
               tried again until a person has looked: Mark as posted with its link, or Try again (confirm_not_posted).
   A Sending try older than VIDEO_SENDING_STALE_AFTER (the app stopped part-way) counts as unknown.
   Whoever pressed Publish, whoever saved the video, sent it for approval or scheduled it hear how it ended. At a
   scheduled time, a try that didn't post it brings the usual reminder to post it by hand, with the reason.
   How long each step took is kept with the try's audit row (`timings`, seconds; the Activity log shows it) and
   written to the backend's terminal as it goes (the user's request, 22 Dec 2026, after a scheduled try took 7½
   minutes).

What is posted: the saved MP4 and the caption the Director approved (VideoReview.caption; its #tags become LinkedIn
hashtags), with the video's title. Subtitles and a thumbnail are not uploaded.

remove() deletes the video's post on LinkedIn (when the app knows its ID) and puts the video back to Ready to post, its
schedule cleared. For a video someone posted by hand with no such ID, it only moves it back (app_only).
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func

from app import linkedin
from app import video_reviews as reviews
from app.activity import VIDEO_STEP_NAMES, seconds_text, steps_text
from app.db.models import AuditLog, SavedVideo, User, VideoPostAttempt
from app.db.models import Video as VideoRow
from app.db.session import get_session
from app.linkedin_posting import PublishRefused, Removal
from app.storage import resolve_saved_video_path
from app.workflow import (
    ATTEMPT_POSTED,
    ATTEMPT_REJECTED,
    ATTEMPT_SENDING,
    ATTEMPT_UNKNOWN,
    VIDEO_SENDING_STALE_AFTER,
    attempt_state,
)

logger = logging.getLogger(__name__)

PLATFORM = "LinkedIn"
SAVED = "ready"  # saved_videos.status of a video whose MP4 is saved

# How far a Sending try has got (video_post_attempts.step).
STEP_UPLOAD = "upload"
STEP_PROCESSING = "processing"
STEP_POST = "post"

NO_SAVED_VIDEO = "This saved video doesn't exist any more."
COPY_OF_REMOVED = ("LinkedIn still sees this as a copy of the video post that was removed, so it didn't post it again. "
                   "Try again later.")
NOT_REMOVABLE = ("The app can't delete this video on LinkedIn: it was posted by hand, so the app doesn't know which "
                 "post it is. Delete it on LinkedIn yourself, then move it back to Ready to post.")


@dataclass(frozen=True)
class _Claim:
    attempt_id: int
    saved_id: int
    video_row_id: int
    title: str
    caption: str
    path: Path


class _StepClock:
    """How long each step of one try takes: a line in the backend's terminal at each step, and the `timings` kept with
    the try's audit row (seconds per step, and the total)."""

    def __init__(self, saved_id: int, scheduled: bool):
        self.saved_id = saved_id
        self.step = STEP_UPLOAD
        self.began = self._since = time.monotonic()
        self.seconds: dict[str, float] = {}
        logger.info("Saved video %s: posting it on LinkedIn%s. Step: %s", saved_id,
                    " at its scheduled time" if scheduled else "", VIDEO_STEP_NAMES[self.step])

    def _close(self) -> float:
        now = time.monotonic()
        took = now - self._since
        self.seconds[self.step] = round(self.seconds.get(self.step, 0.0) + took, 1)
        self._since = now
        return took

    def next(self, step: str) -> None:
        took = self._close()
        logger.info("Saved video %s: %s took %s. Step: %s", self.saved_id, VIDEO_STEP_NAMES[self.step],
                    seconds_text(took), VIDEO_STEP_NAMES.get(step, step))
        self.step = step

    def finish(self, outcome: str) -> dict[str, float]:
        self._close()
        timings = {**self.seconds, "total": round(time.monotonic() - self.began, 1)}
        logger.info("Saved video %s: %s after %s (%s)", self.saved_id, outcome, seconds_text(timings["total"]),
                    steps_text(timings))
        return timings


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


# ---------------------------------------------------------------------------------------------
# The latest try, as the lists and the dialog show it
# ---------------------------------------------------------------------------------------------
def latest_attempt(session, saved_id: int) -> VideoPostAttempt | None:
    return (
        session.query(VideoPostAttempt)
        .filter_by(saved_video_id=saved_id)
        .order_by(VideoPostAttempt.id.desc())
        .first()
    )


def latest_attempts(session, saved_ids: list[int]) -> dict[int, VideoPostAttempt]:
    """The newest try of each of these saved videos (none for a video the app never tried to post)."""
    if not saved_ids:
        return {}
    newest = (
        session.query(func.max(VideoPostAttempt.id))
        .filter(VideoPostAttempt.saved_video_id.in_(saved_ids))
        .group_by(VideoPostAttempt.saved_video_id)
    )
    rows = session.query(VideoPostAttempt).filter(VideoPostAttempt.id.in_(newest)).all()
    return {row.saved_video_id: row for row in rows}


def attempt_view(attempt: VideoPostAttempt | None) -> dict | None:
    """state: Sending | Posted | Rejected | Unknown (a Sending try left too long counts as Unknown); step: how far a
    Sending try has got; message: LinkedIn's reason for a Rejected or Unknown one."""
    if attempt is None:
        return None
    return {
        "state": attempt_state(attempt.state, attempt.attempted_at, stale_after=VIDEO_SENDING_STALE_AFTER),
        "step": attempt.step,
        "message": attempt.message,
        "at": _iso(attempt.attempted_at),
    }


# ---------------------------------------------------------------------------------------------
# Posting
# ---------------------------------------------------------------------------------------------
def _ready_settings() -> linkedin.LinkedInSettings:
    settings = linkedin.linkedin_settings()
    state = linkedin.status()
    if settings is None or not state["can_post"]:
        raise PublishRefused(state.get("message") or "LinkedIn isn't ready to post.")
    return settings


def _claim(saved_id: int, user_id: int | None, confirm_not_posted: bool) -> _Claim:
    """Step 1: the checks and the Sending try, in one transaction with the saved video's row locked."""
    with get_session() as session:
        saved = session.query(SavedVideo).filter(SavedVideo.id == saved_id).with_for_update().one_or_none()
        if saved is None:
            raise PublishRefused(NO_SAVED_VIDEO, 404)
        if saved.status != SAVED:
            raise PublishRefused("Save the video before posting it.")
        if saved.posted_at is not None:
            raise PublishRefused("This video is already posted.")
        latest = reviews.latest_review(session, saved_id)
        if reviews.stage_of(saved, latest) not in reviews.POSTABLE:
            raise PublishRefused("This video can be posted once the Director approves its caption. Send it for "
                                 "approval from its Preview.")
        video = session.get(VideoRow, saved.video_id)
        path = resolve_saved_video_path(saved.file_link)
        if not path.is_file():
            raise PublishRefused("The saved video file is missing from the app's file storage. Save it again first.")
        size = path.stat().st_size
        if size > linkedin.MAX_VIDEO_BYTES:
            raise PublishRefused(f"The video is {size / 1024 / 1024:,.0f} MB. LinkedIn takes videos up to 500 MB.")
        if size < linkedin.MIN_VIDEO_BYTES:
            raise PublishRefused("The saved video file is too small for LinkedIn (it needs at least 75 KB). Save it "
                                 "again first.")
        duration = video.duration_seconds if video else None
        if duration and not linkedin.MIN_VIDEO_SECONDS <= duration <= linkedin.MAX_VIDEO_SECONDS:
            raise PublishRefused("LinkedIn takes videos from 3 seconds to 30 minutes long.")
        caption = (latest.caption if latest else "") or ""
        if len(caption) > linkedin.MAX_COMMENTARY_CHARS:
            raise PublishRefused(f"The approved caption is longer than LinkedIn allows "
                                 f"({linkedin.MAX_COMMENTARY_CHARS:,} characters).")

        last = latest_attempt(session, saved_id)
        last_state = attempt_view(last)["state"] if last else None
        if last_state == ATTEMPT_SENDING:
            raise PublishRefused("This video is being posted on LinkedIn right now. It can take a few minutes; the app "
                                 "tells you when it's done.")
        if last_state == ATTEMPT_UNKNOWN and not confirm_not_posted:
            raise PublishRefused("The last try may have posted it. Check LinkedIn: if the video is there, use Mark as "
                                 "posted with its link; if it isn't, press Try again.")

        attempt = VideoPostAttempt(saved_video_id=saved_id, state=ATTEMPT_SENDING, step=STEP_UPLOAD,
                                   attempted_by_id=user_id, attempted_at=_now())
        session.add(attempt)
        session.flush()
        return _Claim(
            attempt_id=attempt.id,
            saved_id=saved_id,
            video_row_id=saved.video_id,
            title=(video.title if video else "") or "Video",
            caption=caption,
            path=path,
        )


def _set_step(attempt_id: int, step: str, video_urn: str | None = None) -> None:
    with get_session() as session:
        attempt = session.get(VideoPostAttempt, attempt_id)
        if attempt is None:  # the saved video was deleted meanwhile
            return
        attempt.step = step
        if video_urn:
            attempt.video_urn = video_urn


def _finish_posted(claim: _Claim, user_id: int | None, urn: str | None, *, confirm_not_posted: bool,
                   scheduled: bool, duplicate: bool = False, timings: dict | None = None) -> None:
    """Step 3, success: the video is Posted with its LinkedIn link, and the people around it hear of it."""
    url = linkedin.post_url(urn) if urn else None
    with get_session() as session:
        attempt = session.get(VideoPostAttempt, claim.attempt_id)
        if attempt is not None:
            attempt.state = ATTEMPT_POSTED
            attempt.step = None
            attempt.response_code = 422 if duplicate else 201
            attempt.platform_post_id = urn or None
        saved = session.query(SavedVideo).filter(SavedVideo.id == claim.saved_id).with_for_update().one_or_none()
        if saved is None:
            logger.warning("Saved video %s was deleted while it was being posted on LinkedIn (%s)", claim.saved_id, urn)
        else:
            if saved.posted_at is None:  # someone may have marked it posted by hand meanwhile
                saved.posted_at = _now()
                saved.posted_by_id = user_id
                saved.post_url = url
            saved.platform_post_id = urn or None
            latest = reviews.latest_review(session, claim.saved_id)
            others = [u for u in (*reviews.creators(saved, latest), saved.scheduled_by_id) if u and u != user_id]
            link = reviews.creator_link(claim.saved_id)
            if scheduled:
                reviews.notify(session, [user_id, *others], "post_posted",
                               f"The video \"{claim.title}\" was posted on LinkedIn at its scheduled time.", link)
            else:
                who = session.get(User, user_id) if user_id else None
                reviews.notify(session, [user_id], "post_posted", f"The video \"{claim.title}\" is on LinkedIn now.",
                               link)
                reviews.notify(session, others, "post_posted",
                               f"{who.name if who else 'Someone'} posted the video \"{claim.title}\" on LinkedIn.",
                               link)
        session.add(
            AuditLog(
                user_id=user_id,
                action="publish_video",
                entity_type="video",
                entity_id=str(claim.video_row_id),
                details={"title": claim.title, "saved_video_id": claim.saved_id, "platform": PLATFORM,
                         "post_url": url, "platform_post_id": urn or None, "attempt_id": claim.attempt_id,
                         "caption": claim.caption, "confirm_not_posted": confirm_not_posted, "scheduled": scheduled,
                         "already_on_linkedin": duplicate, "timings": timings},
            )
        )


def _finish_failed(claim: _Claim, user_id: int | None, state: str, error: linkedin.LinkedInError, step: str, *,
                   confirm_not_posted: bool, scheduled: bool, timings: dict | None = None) -> None:
    """Step 3, rejected or unknown: the try records why; the video itself is unchanged. Whoever pressed Publish hears
    of it (they may have closed the dialog); at a scheduled time, whoever scheduled and saved it get the reminder."""
    from app.scheduler import due_video_message  # here: the scheduler imports this module when a video is due

    with get_session() as session:
        attempt = session.get(VideoPostAttempt, claim.attempt_id)
        if attempt is not None:
            attempt.state = state
            attempt.step = step
            attempt.response_code = error.status
            attempt.error_type = (error.code or step)[:100]
            attempt.message = error.message
        saved = session.get(SavedVideo, claim.saved_id)
        link = reviews.creator_link(claim.saved_id)
        if saved is not None and scheduled and saved.scheduled_for is not None:
            if state == ATTEMPT_UNKNOWN:
                reason = ("The app tried to post it, but LinkedIn didn't confirm it. Check LinkedIn first; if it's "
                          "there, use Mark as posted with its link.")
            else:
                reason = f"The app couldn't post it by itself. {error.message}"
            message = f"{due_video_message(claim.title, saved.scheduled_for)} {reason}"
            reviews.notify(session, [saved.scheduled_by_id, saved.saved_by_id], "post_due", message, link)
        elif saved is not None and not scheduled:
            if state == ATTEMPT_UNKNOWN:
                message = (f"LinkedIn didn't confirm the video \"{claim.title}\". Check LinkedIn before trying "
                           "again: if it's there, use Mark as posted with its link.")
            else:
                message = f"LinkedIn didn't post the video \"{claim.title}\". {error.message}"
            reviews.notify(session, [user_id], "post_failed", message, link)
        session.add(
            AuditLog(
                user_id=user_id,
                action="publish_video_unknown" if state == ATTEMPT_UNKNOWN else "publish_video_failed",
                entity_type="video",
                entity_id=str(claim.video_row_id),
                details={"title": claim.title, "saved_video_id": claim.saved_id, "platform": PLATFORM,
                         "attempt_id": claim.attempt_id, "step": step, "status": error.status, "code": error.code,
                         "message": error.message, "confirm_not_posted": confirm_not_posted, "scheduled": scheduled,
                         "timings": timings},
            )
        )


def _was_removed(claim: _Claim, urn: str) -> bool:
    """Whether `urn` is a post of this video that the app deleted on LinkedIn (Remove from LinkedIn): LinkedIn may call
    a new post a copy of it, which must not mark the video as posted with a dead link."""
    with get_session() as session:
        removals = session.query(AuditLog.details).filter_by(
            action="remove_video_from_linkedin", entity_type="video", entity_id=str(claim.video_row_id)
        )
        return any((details or {}).get("deleted_urn") == urn for (details,) in removals)


def _run(settings: linkedin.LinkedInSettings, claim: _Claim, user_id: int | None, *, confirm_not_posted: bool,
         scheduled: bool) -> None:
    """Step 2, in the background: upload the MP4, wait for LinkedIn to process it, create the post; then step 3."""
    clock = _StepClock(claim.saved_id, scheduled)

    def finish(outcome: str) -> dict:
        return {"confirm_not_posted": confirm_not_posted, "scheduled": scheduled, "timings": clock.finish(outcome)}

    def on_step(name: str) -> None:
        clock.next(name)
        _set_step(claim.attempt_id, name)

    step = STEP_UPLOAD
    text = linkedin.commentary(claim.caption, [])
    try:
        author = settings.organization_urn if settings.posts_to_page else linkedin.cached_profile(settings).urn
        video_urn = linkedin.upload_video(settings, author, claim.path, on_step=on_step)
        step = STEP_POST
        clock.next(STEP_POST)
        _set_step(claim.attempt_id, STEP_POST, video_urn)
        urn = linkedin.create_video_post(settings, author, text, video_urn, claim.title)
    except linkedin.AlreadyPosted as exc:
        if exc.urn and _was_removed(claim, exc.urn):
            error = linkedin.LinkedInError(COPY_OF_REMOVED, exc.status, "DUPLICATE_OF_REMOVED")
            return _finish_failed(claim, user_id, ATTEMPT_REJECTED, error, step,
                                  **finish("not posted: a copy of the removed post"))
        return _finish_posted(claim, user_id, exc.urn, duplicate=True, **finish("already on LinkedIn"))
    except linkedin.PostMaybeSent as exc:
        found = linkedin.find_recent_post(settings, text)
        if found:
            return _finish_posted(claim, user_id, found, **finish("posted on LinkedIn (found after no answer)"))
        return _finish_failed(claim, user_id, ATTEMPT_UNKNOWN, exc, step,
                              **finish(f"unclear whether it posted: {exc.message}"))
    except linkedin.LinkedInError as exc:
        if exc.status == 401:
            linkedin.clear_cache()  # the Admin card and the Approved page then show the token's real state
        return _finish_failed(claim, user_id, ATTEMPT_REJECTED, exc, step, **finish(f"not posted: {exc.message}"))
    except Exception:  # a bug or a file problem; once the create call has started, the post may exist
        logger.exception("Posting saved video %s on LinkedIn failed at the %s step", claim.saved_id, step)
        error = linkedin.LinkedInError("Something went wrong while posting the video. Please try again.", None,
                                       "app_error")
        state_after = ATTEMPT_UNKNOWN if step == STEP_POST else ATTEMPT_REJECTED
        return _finish_failed(claim, user_id, state_after, error, step, **finish("stopped by an error in the app"))
    return _finish_posted(claim, user_id, urn or None, **finish("posted on LinkedIn"))


def _run_safely(*args, **kwargs) -> None:
    try:
        _run(*args, **kwargs)
    except Exception:  # recording the outcome failed (say the database was unreachable): the try turns Unknown later
        logger.exception("Recording how posting a saved video on LinkedIn ended failed")


def _launch(work) -> None:
    """Runs `work` in a background thread (tests run it at once)."""
    threading.Thread(target=work, name="linkedin-video-post", daemon=True).start()


def start(saved_id: int, user_id: int | None, *, confirm_not_posted: bool = False, scheduled: bool = False) -> None:
    """Starts posting the saved video on LinkedIn, as the profile or page in backend/.env, and returns at once: the
    upload runs in the background (see the module's notes). `scheduled`: the scheduler is posting it at its scheduled
    time, for `user_id`, who scheduled it. PublishRefused (nothing sent, no try recorded) when it can't start."""
    settings = _ready_settings()
    claim = _claim(saved_id, user_id, confirm_not_posted)
    _launch(lambda: _run_safely(settings, claim, user_id, confirm_not_posted=confirm_not_posted, scheduled=scheduled))


# ---------------------------------------------------------------------------------------------
# Remove from LinkedIn
# ---------------------------------------------------------------------------------------------
def remove(saved_id: int, user_id: int, *, app_only: bool = False) -> Removal:
    """Takes a posted video off LinkedIn and puts it back to Ready to post, its schedule cleared, so it can be posted
    or scheduled again (Marketing Head, Director, Admin; the router checks the role). `app_only`: it was posted by hand
    and the app knows no ID to delete it by, so only move it back. PublishRefused when it can't; nothing changes then,
    also when LinkedIn refuses the delete."""
    with get_session() as session:
        saved = session.get(SavedVideo, saved_id)
        if saved is None:
            raise PublishRefused(NO_SAVED_VIDEO, 404)
        if saved.posted_at is None:
            raise PublishRefused("This video isn't marked as posted, so there's nothing to remove.")
        known_id, link = saved.platform_post_id, saved.post_url

    urn = linkedin.deletable_urn(known_id, link)
    if urn is None and not app_only:
        raise PublishRefused(NOT_REMOVABLE)
    if urn is not None:
        try:
            linkedin.delete_published(known_id, link)  # outside any transaction: no row stays locked while it waits
        except linkedin.LinkedInError as exc:
            raise PublishRefused(exc.message, 502) from exc

    with get_session() as session:
        saved = session.query(SavedVideo).filter(SavedVideo.id == saved_id).with_for_update().one_or_none()
        if urn is not None:
            done = Removal("removed", "Removed from LinkedIn. It's back in Ready to post.")
        else:
            done = Removal("moved_back", "Moved back to Ready to post. Delete it on LinkedIn yourself if it's still "
                                         "there.")
        if saved is None or saved.posted_at is None:  # deleted, or someone else took it back meanwhile
            return done
        video = session.get(VideoRow, saved.video_id)
        title = (video.title if video else "") or "Video"
        posted_by_id = saved.posted_by_id
        saved.posted_at = None
        saved.posted_by_id = None
        saved.post_url = None
        saved.platform_post_id = None
        # The old time is over: without this the video would show as Scheduled for a time in the past.
        saved.scheduled_for = None
        saved.scheduled_by_id = None
        saved.due_notified_at = None
        latest = reviews.latest_review(session, saved_id)
        who = session.get(User, user_id)
        name = who.name if who else "Someone"
        if urn is not None:
            message = f"{name} removed the video \"{title}\" from LinkedIn. It's back in Ready to post."
        else:
            message = (f"{name} moved the video \"{title}\" back to Ready to post. It was posted by hand, so it has to "
                       "be deleted on LinkedIn by hand.")
        recipients = [u for u in (*reviews.creators(saved, latest), posted_by_id) if u and u != user_id]
        reviews.notify(session, recipients, "post_removed", message, reviews.creator_link(saved_id))
        session.add(
            AuditLog(
                user_id=user_id,
                action="remove_video_from_linkedin",
                entity_type="video",
                entity_id=str(saved.video_id),
                details={"title": title, "saved_video_id": saved_id, "platform": PLATFORM, "post_url": link,
                         "platform_post_id": known_id, "deleted_urn": urn, "removed_on_linkedin": urn is not None},
            )
        )
        return done
