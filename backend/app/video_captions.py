"""Captions for posting a saved video on LinkedIn (Generate caption in the saved video's Preview): written by the model
from the video's transcript, stored when the video was saved (video_agent/transcripts.py, video_agent/caption.py),
once, then kept; Write again writes a new one. The person edits it and sends it for approval (app/video_reviews.py).

A caption is kept in audit_log (action "video_caption_written", entity_type "video", entity_id = the kept video's id,
the same way topic sources and citations are kept), so it stays with the video when its saved copy is saved again,
and the newest one is shown. A caption written after a reviewer sent the video back names that review
(after_review_id), so the Preview shows it instead of the caption that was sent. Asking twice, or two people at once,
waits for the caption being written instead of paying for a second one.
"""
from __future__ import annotations

import logging
import threading

from app.db.models import AuditLog, Platform, User
from app.db.models import Video as VideoRow
from app.db.session import get_session
from content_agent.config import load_config as load_content_config
from content_agent.llm_client import ContentLLM, ContentLLMError
from research_agent.fetchers._http import FetchError
from video_agent import caption as writer
from video_agent import transcripts

logger = logging.getLogger(__name__)

ACTION = "video_caption_written"
PLATFORM = "LinkedIn"

FROM_TRANSCRIPT = "transcript"
NO_TRANSCRIPT = "no_transcript"  # YouTube has no subtitles for the video
TRANSCRIPT_UNREADABLE = "transcript_unreadable"  # YouTube couldn't be read this time
NOTES = {
    FROM_TRANSCRIPT: "Written by AI from what is said in the video (its transcript). Check and edit it before you "
                     "send it for approval.",
    NO_TRANSCRIPT: "YouTube has no transcript for this video, so AI wrote it from the title and YouTube description. "
                   "Check it before you send it for approval.",
    TRANSCRIPT_UNREADABLE: "YouTube's transcript couldn't be read just now, so AI wrote it from the title and YouTube "
                           "description. Write again to try the transcript again.",
}

_locks: dict[int, threading.Lock] = {}
_locks_guard = threading.Lock()


class CaptionError(Exception):
    """The caption couldn't be written; the message is a plain sentence for the person."""


def _lock(video_row_id: int) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(video_row_id, threading.Lock())


def _name(session, user_id: int | None) -> str | None:
    user = session.get(User, user_id) if user_id else None
    return user.name if user else None


def _as_item(row: AuditLog, written_by: str | None, fresh: bool = False) -> dict:
    d = row.details or {}
    caption, hashtags = d.get("caption") or "", list(d.get("hashtags") or [])
    source = d.get("from") or FROM_TRANSCRIPT
    return {
        "caption": caption,
        "hashtags": hashtags,
        "text": writer.VideoCaption(caption, hashtags).text,
        "from": source,
        "note": NOTES.get(source, NOTES[FROM_TRANSCRIPT]),
        "written_at": row.created_at.isoformat() if row.created_at else None,
        "written_by": written_by,
        "fresh": fresh,  # written by this request (the Preview types it out), not one kept from before
        "after_review_id": d.get("after_review_id"),  # the review that sent the video back before it was written
    }


def latest_in(session, video_row_id: int) -> dict | None:
    """The newest caption written for the kept video, or None, read in the caller's database session."""
    row = (
        session.query(AuditLog)
        .filter(AuditLog.action == ACTION, AuditLog.entity_type == "video", AuditLog.entity_id == str(video_row_id))
        .order_by(AuditLog.id.desc())
        .first()
    )
    if row is None:
        return None
    return _as_item(row, _name(session, row.user_id))


def latest(video_row_id: int) -> dict | None:
    """The newest caption written for the kept video, or None."""
    with get_session() as session:
        return latest_in(session, video_row_id)


def _material(video_row_id: int) -> tuple[dict, dict | None]:
    with get_session() as session:
        video = session.get(VideoRow, video_row_id)
        if video is None:
            raise CaptionError("This video isn't in the kept videos any more.")
        platform = session.query(Platform).filter_by(name=PLATFORM).one_or_none()
        facts = {"url": video.url, "title": video.title, "channel": video.channel,
                 "duration_seconds": video.duration_seconds, "description": video.description}
        return facts, (platform.tone_rules if platform else None)


def caption_for(
    video_row_id: int, saved_id: int, user_id: int | None, rewrite: bool = False, after_review_id: int | None = None
) -> dict:
    """The caption for posting the video: the newest one written, or (none yet, or rewrite) a new one. `after_review_id`:
    the newest review of the saved video, kept with a new caption (see the module notes). Raises CaptionError with a
    plain sentence when it can't be written."""
    if not rewrite and (kept := latest(video_row_id)) is not None:
        return kept
    with _lock(video_row_id):
        if not rewrite and (kept := latest(video_row_id)) is not None:  # written while this request waited
            return kept
        facts, tone_rules = _material(video_row_id)

        # The transcript stored when the video was saved; read now (and stored) for a video saved before that.
        try:
            transcript = transcripts.keep_transcript(facts["url"], facts["duration_seconds"])
            source = FROM_TRANSCRIPT if transcript.available else NO_TRANSCRIPT
            text = transcript.text if transcript.available else None
        except FetchError as exc:
            logger.warning("Transcript of %s couldn't be read for its caption: %s", facts["url"], exc)
            source, text = TRANSCRIPT_UNREADABLE, None

        try:
            llm = ContentLLM(load_content_config().azure)
            written = writer.write_caption(
                llm, title=facts["title"], channel=facts["channel"], description=facts["description"],
                transcript=text, tone_rules=tone_rules,
            )
        except ContentLLMError as exc:
            logger.warning("Caption for video %s couldn't be written: %s", video_row_id, exc)
            raise CaptionError("The AI model couldn't write a caption just now. Try again in a minute, or write "
                               "your own.") from exc

        with get_session() as session:
            row = AuditLog(
                user_id=user_id,
                action=ACTION,
                entity_type="video",
                entity_id=str(video_row_id),
                details={"caption": written.caption, "hashtags": written.hashtags, "from": source,
                         "saved_video_id": saved_id, "rewrite": rewrite, "problems": written.problems,
                         "after_review_id": after_review_id},
            )
            session.add(row)
            session.flush()
            return _as_item(row, _name(session, user_id), fresh=True)
