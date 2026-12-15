"""Saved videos: Save on the Video Agent page downloads a kept video in the background (video_agent/downloader.py) into
the app's file storage, recorded in `saved_videos`; the Saved videos page lists them, and can save one again or delete
it.

- Save answers at once; the download runs in a background thread of this API process, at most MAX_DOWNLOADS at a time
  (the others wait their turn). Its progress lives in memory here (progress): the page asks for it about every second
  while it runs (GET /videos/saved/progress, which doesn't touch the database, so it answers at once).
- When it's done, or failed, whoever saved it gets an in-app notification.
- A download cut off by a server restart is marked as failed when the server starts again (fail_interrupted_saves),
  so it can be saved again.
- The saved MP4 is served through short-lived signed links (file_links), which a <video> element and a plain download
  link can use without the sign-in header. Each saved video also has a poster (a still from it, <stem>.jpg beside the
  MP4, made when it's saved or when first asked for) behind a signed link that names the file (poster_link).
- Deleting a video that is still saving stops its download (stop); the download then removes its own part files.
- Once a video is saved, its transcript (what is said in it) is stored in the database (keep_transcript), so its
  LinkedIn caption (app/video_captions.py) is written from it without reading YouTube again.
"""
from __future__ import annotations

import dataclasses
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from itsdangerous import BadSignature, SignatureExpired

from app.auth import link_signer, stable_signer
from app.db.models import AuditLog, Notification, SavedVideo
from app.db.session import get_session
from app.storage import SAVED_VIDEO_ROOT, resolve_saved_video_path
from research_agent.fetchers._http import FetchError
from video_agent import transcripts
from video_agent.downloader import (
    FINISHING,
    PREPARING,
    DownloadProgress,
    DownloadStopped,
    VideoDownloadError,
    download_video,
    has_ffmpeg,
    make_poster,
    remove_download,
)

logger = logging.getLogger(__name__)

SAVING, READY, FAILED = "saving", "ready", "failed"
WAITING = "waiting"  # progress stage: for a free download slot
DONE = "done"  # progress stage: recorded; the row says ready (kept DONE_KEEP_SECONDS, so the page shows 100% at once)
RECORDING = 99  # percent while the saved video is recorded; 100 is done
DONE_KEEP_SECONDS = 120
MAX_DOWNLOADS = 2
LINK_MAX_AGE_SECONDS = 3600  # a preview or download link works for an hour
RESTARTED = "The server restarted during the download."
NO_FFMPEG = (
    "ffmpeg isn't installed where the app runs, so the video can't be saved in its highest resolution. Install it "
    "(winget install yt-dlp.FFmpeg) and try again."
)

_slots = threading.BoundedSemaphore(MAX_DOWNLOADS)
# saved_videos.id -> its DownloadProgress as a dict (stage, percent, downloaded_bytes, total_bytes, resolution), from
# Save until the row says failed, or for a while after it says ready (stage done). Each update replaces the whole dict,
# so a reader never sees half of one.
_progress: dict[int, dict] = {}
_done_at: dict[int, float] = {}  # saved_videos.id -> when its save was recorded (time.monotonic)
_stopping: set[int] = set()  # saved_videos.id of deleted videos whose download should stop
_LINK_SALT = "saved-video-file"
_POSTER_SALT = "saved-video-poster"
_poster_locks: dict[str, threading.Lock] = {}
_poster_locks_guard = threading.Lock()
SAVED_VIDEOS_PAGE = "/saved-videos"


def _as_dict(progress: DownloadProgress) -> dict:
    return dataclasses.asdict(progress)


def progress(saved_id: int) -> dict | None:
    """How far a save has got (stage done: it's recorded); None when it failed, or no save of it ran here lately."""
    return _progress.get(saved_id)


def is_running(saved_id: int) -> bool:
    p = _progress.get(saved_id)
    return p is not None and p["stage"] != DONE


def waiting_progress() -> dict:
    return _as_dict(DownloadProgress(WAITING, 0))


def start(saved_id: int, url: str, title: str, user_id: int | None, duration: int | None = None) -> None:
    """Downloads in a background thread. The row must already be marked saving, with file_link set to the stem.
    duration (seconds) picks the still for its poster."""
    _stopping.discard(saved_id)
    now = time.monotonic()
    for done_id, at in list(_done_at.items()):  # forget finished saves the page has had time to see
        if done_id == saved_id or now - at > DONE_KEEP_SECONDS:
            _done_at.pop(done_id, None)
            _progress.pop(done_id, None)
    busy = sum(1 for p in list(_progress.values()) if p["stage"] not in (WAITING, DONE))
    _progress[saved_id] = waiting_progress() if busy >= MAX_DOWNLOADS else _as_dict(DownloadProgress(PREPARING, 0))
    threading.Thread(
        target=_download, args=(saved_id, url, title, user_id, duration), name=f"save-video-{saved_id}", daemon=True
    ).start()


def stop(saved_id: int) -> None:
    """Its saved video is deleted: a download still running stops at its next step (one waiting never starts)."""
    p = _progress.get(saved_id)
    if p is not None and p["stage"] != DONE:
        _stopping.add(saved_id)


def _download(saved_id: int, url: str, title: str, user_id: int | None, duration: int | None) -> None:
    try:
        _download_and_record(saved_id, url, title, user_id, duration)
    finally:
        _stopping.discard(saved_id)
        if saved_id not in _done_at:
            _progress.pop(saved_id, None)


def _download_and_record(saved_id: int, url: str, title: str, user_id: int | None, duration: int | None) -> None:
    with _slots:
        with get_session() as session:
            saved = session.get(SavedVideo, saved_id)
            if saved is None or saved.status != SAVING:
                return
            stem = saved.file_link
        if not has_ffmpeg():  # without it YouTube gives 360p at best: never saved as if it were the highest
            _fail(saved_id, title, user_id, NO_FFMPEG)
            return
        _progress[saved_id] = _as_dict(DownloadProgress(PREPARING, 0))
        try:
            downloaded = download_video(
                url,
                SAVED_VIDEO_ROOT,
                stem=stem,
                on_progress=lambda p: _progress.__setitem__(saved_id, _as_dict(p)),
                should_stop=lambda: saved_id in _stopping,
            )
        except DownloadStopped:
            logger.info("Saving video %s stopped: it was deleted.", saved_id)
            return
        except VideoDownloadError as exc:
            if exc.network:
                _fail(saved_id, title, user_id, f"Couldn't download the video: {exc}. Try again in a minute.")
            else:
                _fail(saved_id, title, user_id, f"YouTube didn't let the video download: {exc}")
            return
        except Exception:
            logger.exception("Saving video %s failed.", saved_id)
            _fail(saved_id, title, user_id, "Something went wrong while saving. Try again.")
            return
    # Downloaded; being recorded.
    _progress[saved_id] = _as_dict(
        DownloadProgress(FINISHING, RECORDING, downloaded.size, downloaded.size, downloaded.resolution)
    )
    make_poster(downloaded.path, poster_path(downloaded.path.name), poster_at(duration))

    try:
        with get_session() as session:
            saved = session.get(SavedVideo, saved_id)
            if saved is None:  # deleted meanwhile
                remove_files(downloaded.path.name)
                return
            saved.status = READY
            saved.error = None
            saved.file_link = downloaded.path.name
            saved.file_size = downloaded.size
            saved.resolution = downloaded.resolution
            session.add(
                AuditLog(
                    user_id=user_id,
                    action="save_video",
                    entity_type="video",
                    entity_id=str(saved.video_id),
                    details={"file_size": downloaded.size, "resolution": downloaded.resolution},
                )
            )
            if user_id:
                session.add(
                    Notification(
                        user_id=user_id,
                        type="video_saved",
                        message=f"“{title}” is saved. Preview it, download it or post it on LinkedIn from Saved "
                        "videos.",
                        link=SAVED_VIDEOS_PAGE,
                    )
                )
    except Exception:
        logger.exception("Recording saved video %s failed.", saved_id)
        remove_files(downloaded.path.name)
        _fail(saved_id, title, user_id, "The video downloaded, but the app couldn't record it. Try again.")
    else:
        _done_at[saved_id] = time.monotonic()
        _progress[saved_id] = {**_progress[saved_id], "stage": DONE, "percent": 100}
        keep_transcript(url, duration)


def keep_transcript(url: str, duration: int | None) -> None:
    """Stores the saved video's transcript (once; video_agent/transcripts.py), for its LinkedIn caption. Never fails the
    save: a transcript YouTube couldn't give this time is read when the caption is first written."""
    try:
        transcripts.keep_transcript(url, duration)
    except FetchError as exc:
        logger.info("Transcript of %s not stored now (%s); it's read when its caption is written.", url, exc)
    except Exception:
        logger.exception("Storing the transcript of %s failed.", url)


def _fail(saved_id: int, title: str, user_id: int | None, reason: str) -> None:
    with get_session() as session:
        saved = session.get(SavedVideo, saved_id)
        if saved is None:
            return
        saved.status = FAILED
        saved.error = reason
        session.add(
            AuditLog(user_id=user_id, action="save_video_failed", entity_type="video",
                     entity_id=str(saved.video_id), details={"reason": reason})
        )
        if user_id:
            session.add(
                Notification(user_id=user_id, type="video_save_failed",
                             message=f"“{title}” couldn't be saved. {reason}", link=SAVED_VIDEOS_PAGE)
            )


def fail_interrupted_saves() -> int:
    """At server start: downloads still marked saving were cut off by the restart. Marks them failed and removes
    their part files. Returns how many."""
    with get_session() as session:
        rows = session.query(SavedVideo).filter_by(status=SAVING).all()
        for saved in rows:
            remove_download(SAVED_VIDEO_ROOT, Path(saved.file_link).stem)
            saved.status = FAILED
            saved.error = RESTARTED
        return len(rows)


def claim_retry(session, saved_id: int, stem: str, user_id: int, from_status: str = FAILED) -> bool:
    """Marks a failed save (or, for Save again, a saved one) as saving again, in one UPDATE, so two clicks at once can't
    both start a download. Whether it was posted on LinkedIn is kept. False when it isn't from_status (any more). The
    caller commits, removes a saved one's old files (remove_files) and then calls start."""
    changed = (
        session.query(SavedVideo)
        .filter(SavedVideo.id == saved_id, SavedVideo.status == from_status)
        .update(
            {
                SavedVideo.status: SAVING,
                SavedVideo.error: None,
                SavedVideo.file_link: stem,
                SavedVideo.file_size: None,
                SavedVideo.resolution: None,
                SavedVideo.saved_by_id: user_id,
                SavedVideo.saved_at: datetime.now(timezone.utc),
            },
            synchronize_session=False,
        )
    )
    return changed == 1


def mark_missing(saved_id: int) -> None:
    """The saved MP4 is gone from the file storage: Save can download it again."""
    with get_session() as session:
        saved = session.get(SavedVideo, saved_id)
        if saved is not None and saved.status == READY:
            saved.status = FAILED
            saved.error = "The saved file is missing from the app's file storage."


def remove_files(file_link: str) -> None:
    """Deletes a saved video's files: the MP4 (or what is left of its download) and its poster."""
    remove_download(SAVED_VIDEO_ROOT, Path(file_link).stem)


def poster_at(duration: int | None) -> float:
    """Where the poster's still is taken: a quarter in, past the opening title."""
    return max(1.0, duration * 0.25) if duration else 1.0


def poster_path(file_link: str) -> Path:
    return SAVED_VIDEO_ROOT / f"{Path(file_link).stem}.jpg"


def poster_link(saved_id: int, file_link: str, duration: int | None) -> str:
    """Path (on this API) of the saved video's poster. The key names the file, so the link stays the same (the browser
    caches the image) until the video is saved again or deleted, when it stops working."""
    key = stable_signer(_POSTER_SALT).dumps([saved_id, file_link, poster_at(duration)])
    return f"/videos/saved/{saved_id}/poster?key={key}"


def poster_for(saved_id: int, key: str) -> Path | None:
    """The poster a poster_link names, made now if it isn't yet (older saves); None for a key that isn't valid for this
    saved video, or when its file is gone or no still can be made. Doesn't touch the database."""
    try:
        signed_id, file_link, at = stable_signer(_POSTER_SALT).loads(key)
    except (BadSignature, ValueError, TypeError):
        return None
    if signed_id != saved_id:
        return None
    poster = poster_path(file_link)
    if poster.is_file():
        return poster
    with _poster_locks_guard:
        lock = _poster_locks.setdefault(file_link, threading.Lock())
    with lock:  # two requests for the same new poster make it once
        if poster.is_file() or make_poster(resolve_saved_video_path(file_link), poster, float(at)):
            return poster
    return None


def file_links(saved_id: int) -> dict:
    """Paths (on this API) that play and download the saved MP4 for the next hour, without the sign-in header."""
    key = link_signer(_LINK_SALT).dumps(saved_id)
    path = f"/videos/saved/{saved_id}/file?key={key}"
    return {"preview_url": path, "download_url": f"{path}&download=1", "expires_in_seconds": LINK_MAX_AGE_SECONDS}


def link_is_valid(saved_id: int, key: str) -> bool:
    try:
        return link_signer(_LINK_SALT).loads(key, max_age=LINK_MAX_AGE_SECONDS) == saved_id
    except (BadSignature, SignatureExpired):
        return False
