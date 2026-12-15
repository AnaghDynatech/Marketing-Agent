"""A saved video's transcript: what is said in it (its YouTube subtitles, video_agent/subtitles.py), kept in the
database (video_transcripts) so it is read from YouTube only once. It is read when someone saves the video
(app/video_saves.py) and, for a video saved before transcripts were kept, the first time a LinkedIn caption is
written for it (app/video_captions.py). The caption is written from it (video_agent/caption.py).

"YouTube has no subtitles for this video" is a fact about the video, so it is stored too. A read that failed this time
(YouTube blocking or unreachable) stores nothing, so the next try reads it again.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from app.db.models import VideoTranscript
from app.db.session import get_session

from .subtitles import extract_video_id, fetch_subtitles

logger = logging.getLogger(__name__)


@dataclass
class Transcript:
    available: bool  # False: YouTube has no subtitles for this video
    text: str = ""
    language: str | None = None


def stored_transcript(url: str) -> Transcript | None:
    """The stored transcript of the video at this link (looked up by link or by YouTube id), or None when it was never
    read. Doesn't call YouTube."""
    video_id = extract_video_id(url)
    with get_session() as session:
        row = (
            session.query(VideoTranscript)
            .filter(or_(VideoTranscript.video_url == url, VideoTranscript.video_id == video_id))
            .order_by(VideoTranscript.has_transcript.desc(), VideoTranscript.id.desc())
            .first()
        )
        if row is None:
            return None
        return Transcript(row.has_transcript, row.transcript_text or "", row.transcript_language)


def keep_transcript(url: str, duration_seconds: int | None = None) -> Transcript:
    """The video's transcript: the stored one, or read from YouTube now and stored. Raises FetchError when YouTube
    couldn't be read this time (nothing is stored, so the next try reads it again)."""
    stored = stored_transcript(url)
    if stored is not None:
        return stored
    subs = fetch_subtitles(url)
    transcript = Transcript(subs.available, subs.text, subs.language)
    try:
        with get_session() as session:
            session.add(
                VideoTranscript(
                    video_url=url,
                    video_id=extract_video_id(url),
                    has_transcript=subs.available,
                    transcript_text=subs.text or None,
                    transcript_language=subs.language,
                    duration_seconds=duration_seconds,
                )
            )
    except IntegrityError:  # stored meanwhile (two saves or captions at once): the same transcript
        logger.info("Transcript of %s was stored meanwhile.", url)
    return transcript
