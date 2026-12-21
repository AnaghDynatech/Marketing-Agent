"""What is said in a YouTube video (its transcript), kept in the database (video_transcripts) so it is read only once.

It is read when someone saves a video (app/video_saves.py) and, when that read failed or the video was saved before
transcripts were kept, the first time an AI caption is written for it (app/video_captions.py; video_agent/caption.py
writes the caption from it). Video Agent runs don't read transcripts: the scope judge decides from the title and the
YouTube description (Marketing team, 18 Dec 2026), so a run sends YouTube no subtitle requests. YouTube blocks a
computer's subtitle requests for a while after many of them (seen 8 and 18 Dec 2026, after about 20-35 requests in a
few minutes); one request per saved video stays far below that.

Where it comes from, in this order (keep_transcript):
1. The stored transcript: YouTube is not asked again.
2. YouTube's subtitles, read with yt-dlp (video_agent/subtitles.py): the uploader's English subtitles, else YouTube's
   automatic English captions.
3. When YouTube has no subtitles for the video, or refused this time: its sound turned into text
   (video_agent/speech.py), when speech-to-text is set up.

"YouTube has no subtitles for this video" is a fact about the video, so it is stored too (and replaced by the text
from its sound once that is read). A read that failed this time (YouTube refusing or unreachable, and no text from
the sound) stores nothing, so the next try reads it again.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace

from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from app.db.models import VideoTranscript
from app.db.session import get_session
from research_agent.fetchers._http import FetchError

from . import speech
from .subtitles import extract_video_id, fetch_subtitles

logger = logging.getLogger(__name__)

STORED, SUBTITLES, SOUND, NONE = "stored", "YouTube's subtitles", "its sound, turned into text", "none"


@dataclass
class Transcript:
    available: bool  # False: YouTube has no subtitles for this video (and none could be read from its sound)
    text: str = ""
    language: str | None = None
    # Where the text came from this time (STORED, SUBTITLES, SOUND or NONE) and, for the process log, what happened
    # on the way. Not part of the transcript itself, so a stored transcript equals the one first read.
    source: str = field(default="", compare=False)
    note: str = field(default="", compare=False)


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


def _store(url: str, duration_seconds: int | None, transcript: Transcript) -> None:
    """Stores what was read; a text replaces a stored "no subtitles" (the text from the video's sound)."""
    try:
        with get_session() as session:
            row = session.query(VideoTranscript).filter(VideoTranscript.video_url == url).first()
            if row is None:
                session.add(VideoTranscript(
                    video_url=url, video_id=extract_video_id(url), has_transcript=transcript.available,
                    transcript_text=transcript.text or None, transcript_language=transcript.language,
                    duration_seconds=duration_seconds,
                ))
            elif transcript.available and not row.has_transcript:
                row.has_transcript, row.transcript_text = True, transcript.text
                row.transcript_language = transcript.language
    except IntegrityError:  # stored meanwhile (two saves or captions at once): the same transcript
        logger.info("Transcript of %s was stored meanwhile.", url)


def keep_transcript(url: str, duration_seconds: int | None = None) -> Transcript:
    """What is said in the video (see the module notes): stored, or read now and stored. Raises FetchError when
    YouTube couldn't be read this time and nothing could be read from the video's sound either."""
    stored = stored_transcript(url)
    if stored is not None and (stored.available or not speech.enabled()):
        return replace(stored, source=STORED)

    problem: FetchError | None = None
    if stored is None:
        try:
            subs = fetch_subtitles(url)
        except FetchError as exc:
            problem = exc
        else:
            transcript = Transcript(subs.available, subs.text, subs.language)
            _store(url, duration_seconds, transcript)
            if subs.available:
                return replace(transcript, source=SUBTITLES)

    # YouTube gave no subtitles: it has none for this video, or refused this time. What is said, from its sound.
    why = f"YouTube's subtitles couldn't be read ({problem})" if problem else "YouTube has no subtitles for it"
    if speech.enabled():
        try:
            text = speech.transcribe(url)
        except FetchError as exc:
            if problem:
                raise FetchError(f"{why}, and {exc}") from exc
            return Transcript(False, source=NONE, note=f"{why}, and {exc}")
        if text:
            transcript = Transcript(True, text, None)
            _store(url, duration_seconds, transcript)
            return replace(transcript, source=SOUND, note=why)
        why += ", and nothing is said in its sound"
    if problem:
        raise problem
    return Transcript(False, source=NONE, note=why)
