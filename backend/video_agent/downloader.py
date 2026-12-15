"""Downloads a YouTube video as an MP4 with yt-dlp (https://github.com/yt-dlp/yt-dlp): Save on the Video Agent page
(app/video_saves.py) and the test script scripts/download_youtube_video.py.

- YouTube needs a JavaScript runtime for yt-dlp to read its pages: Deno, or Node 22 or newer, on PATH.
- Always the highest resolution YouTube has (4K when the video has it). At the same resolution, H.264 video and AAC
  sound are preferred, as they play everywhere; above 1080p YouTube only has VP9 or AV1, and VP9 is preferred (LinkedIn
  takes VP9). YouTube's AI-upscaled copies (format ids ending "-sr") are skipped: the video is as it was uploaded.
- 720p and up come as separate video and sound streams that ffmpeg joins. ffmpeg is looked for on PATH and, on Windows,
  on PATH as the registry has it now (an install after the API's terminal opened, such as winget's yt-dlp.FFmpeg, is
  only there). Without ffmpeg the best single file with both is downloaded instead, which on YouTube is usually 360p:
  Save refuses that (app/video_saves.py); the test script allows it.
- Progress, when asked, is one percentage for the whole save, so it climbs from the start: 1-8 while yt-dlp reads the
  video on YouTube (a point for each step it reports; that takes a few seconds), 8-96 by the bytes downloaded, 97 while
  ffmpeg joins video and sound. 99 and 100 are the caller's: recording the saved video, and done.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import yt_dlp

_log = logging.getLogger(__name__)

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_PREFIX = re.compile(r"^(?:ERROR:\s*)?(?:\[[^\]]+\]\s*[\w-]+:\s*)?")
# The network failed (YouTube's video server didn't answer, the connection dropped), not YouTube refusing the video.
_NETWORK = re.compile(
    r"timed out|connection (?:reset|refused|aborted)|remote end closed|getaddrinfo|name resolution|unable to connect"
    r"|max retries exceeded|network is unreachable",
    re.IGNORECASE,
)

# yt-dlp's own order (original sound language, then quality, resolution, frame rate), with the codec preferences after
# the resolution, so they never cost resolution.
FORMAT_SORT = ["lang", "quality", "res", "fps", "hdr:12", "vcodec:h264", "acodec:aac"]

PREPARING, DOWNLOADING, FINISHING = "preparing", "downloading", "finishing"
READ_SHARE = 8  # percent reached once the video is read on YouTube
DOWNLOADED = 96  # percent once every stream is downloaded
JOINING = 97  # percent while ffmpeg joins video and sound


class VideoDownloadError(Exception):
    """yt-dlp couldn't download the video. The message is YouTube's reason, without yt-dlp's prefixes; when the network
    failed (`network`), a plain sentence instead of the connection's details."""

    def __init__(self, reason: str, *, network: bool = False):
        super().__init__(reason)
        self.network = network


class DownloadStopped(Exception):
    """The caller asked the download to stop (should_stop), such as when its saved video was deleted."""


@dataclass
class DownloadedVideo:
    path: Path
    size: int  # bytes
    resolution: int | None  # 2160 for 4K: the shorter side, so a vertical Short (1080 x 1920) is 1080p


@dataclass(frozen=True)
class DownloadProgress:
    """How far a download has got. percent is of the whole save (see the module docstring)."""

    stage: str  # preparing (reading the video on YouTube), downloading, finishing (joining video and sound)
    percent: int
    downloaded_bytes: int | None = None
    total_bytes: int | None = None  # None when YouTube doesn't state the sizes
    resolution: int | None = None  # known once the video is read


def _registry_path() -> str:
    """Windows' PATH as it is now (machine, then user), not as this process inherited it."""
    import winreg

    parts = []
    for root, key in (
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        (winreg.HKEY_CURRENT_USER, "Environment"),
    ):
        try:
            with winreg.OpenKey(root, key) as opened:
                value, _ = winreg.QueryValueEx(opened, "Path")
        except OSError:
            continue
        parts.append(os.path.expandvars(value))
    return os.pathsep.join(parts)


def find_ffmpeg() -> str | None:
    """Where ffmpeg is, or None."""
    found = shutil.which("ffmpeg")
    if found is None and sys.platform == "win32":
        found = shutil.which("ffmpeg", path=_registry_path())
    return found


def has_ffmpeg() -> bool:
    return find_ffmpeg() is not None


def ydl_options(out_template: str, *, ffmpeg: str | bool | None = None) -> dict:
    """yt-dlp settings for one video saved at out_template (a yt-dlp output template). ffmpeg: where it is, False when
    there is none, None to look for it."""
    if ffmpeg is None:
        ffmpeg = find_ffmpeg() or False
    options = {
        "outtmpl": out_template,
        "noplaylist": True,  # a watch link that is also in a playlist downloads just that video
        "js_runtimes": {"deno": {}, "node": {}},  # Deno when installed, else Node
        "format": "bv*[format_id!*=-sr]+ba/b" if ffmpeg else "b[ext=mp4]/b",
        "format_sort": FORMAT_SORT,
        "merge_output_format": "mp4",
    }
    if isinstance(ffmpeg, str):
        options["ffmpeg_location"] = ffmpeg
    return options


def _download_error(error: yt_dlp.utils.DownloadError) -> VideoDownloadError:
    reason = _PREFIX.sub("", _ANSI.sub("", str(error))).strip()
    if _NETWORK.search(reason):
        _log.warning("Network error while downloading: %s", reason)
        plain = "the connection to YouTube timed out" if "timed out" in reason.lower() else "the connection to YouTube failed"
        return VideoDownloadError(plain, network=True)
    return VideoDownloadError(reason or "yt-dlp gave no reason.")


def _expected_size(info: dict) -> int:
    """Bytes of the streams yt-dlp picked (video and sound), as YouTube states them; 0 when unknown."""
    parts = info.get("requested_formats") or [info]
    return sum(int(p.get("filesize") or p.get("filesize_approx") or 0) for p in parts)


def _resolution(info: dict) -> int | None:
    sides = [side for side in (info.get("width"), info.get("height")) if side]
    return min(sides) if sides else None


class _Progress:
    """Turns yt-dlp's steps, per-stream bytes and ffmpeg join into one percentage for the whole save. Reports each
    change of stage or percent; the percent never goes down."""

    def __init__(self, report: Callable[[DownloadProgress], None]):
        self.report = report
        self.stage = PREPARING
        self.steps = 0
        self.expected = 0
        self.resolution: int | None = None
        self.bytes_by_file: dict[str, int] = {}
        self.last: DownloadProgress | None = None

    def _send(self, stage: str, percent: int, done: int | None = None, total: int | None = None) -> None:
        percent = max(percent, self.last.percent if self.last else 0)
        if self.last and (self.last.stage, self.last.percent) == (stage, percent):
            return
        self.last = DownloadProgress(stage, percent, done, total, self.resolution)
        self.report(self.last)

    def start(self) -> None:
        self._send(PREPARING, 0)

    def message(self) -> None:
        """yt-dlp logged a line: while it reads the video, each is a step."""
        if self.stage == PREPARING:
            self.steps += 1
            self._send(PREPARING, min(READ_SHARE, self.steps))

    def read(self, info: dict) -> None:
        """The video is read: its streams, their sizes and its resolution are known."""
        self.stage = DOWNLOADING
        self.expected = _expected_size(info)
        self.resolution = _resolution(info)
        self._send(DOWNLOADING, READ_SHARE, 0, self.expected or None)

    def hook(self, status: dict) -> None:
        """yt-dlp's download progress, for one stream at a time."""
        done = status.get("downloaded_bytes") or 0
        if status.get("status") == "finished":
            done = status.get("total_bytes") or done
        self.bytes_by_file[status.get("filename") or ""] = done
        got = sum(self.bytes_by_file.values())
        if self.expected:
            total = max(self.expected, got)
            share = got / total
        else:  # sizes unknown: this stream's own share
            total = None
            stream = status.get("total_bytes") or status.get("total_bytes_estimate") or 0
            share = done / stream if stream else 0
        self._send(DOWNLOADING, READ_SHARE + int(share * (DOWNLOADED - READ_SHARE)), got, total)

    def postprocessor_hook(self, status: dict) -> None:
        if status.get("postprocessor") == "Merger" and status.get("status") == "started":
            self.stage = FINISHING
            self._send(FINISHING, JOINING, self.last.downloaded_bytes if self.last else None,
                       self.last.total_bytes if self.last else None)


class _YtdlpLog:
    """yt-dlp's messages go to this module's log; on_message hears each one (they mark its steps)."""

    def __init__(self, on_message: Callable[[], None] | None = None):
        self.on_message = on_message

    def debug(self, msg: str) -> None:
        _log.debug(msg)
        if self.on_message:
            self.on_message()

    def info(self, msg: str) -> None:
        _log.info(msg)

    def warning(self, msg: str) -> None:
        _log.warning(msg)

    def error(self, msg: str) -> None:
        _log.error(msg)


def download_video(
    url: str,
    dest_dir: Path,
    *,
    stem: str | None = None,
    on_progress: Callable[[DownloadProgress], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> DownloadedVideo:
    """Downloads one video into dest_dir as <stem>.mp4 (a random stem unless one is given). Reports its progress when
    asked. Stops with DownloadStopped as soon as should_stop says so (checked once the video is read, then all through
    the download). Leaves nothing behind when it fails or stops."""

    def check_stop(_status: dict | None = None) -> None:
        if should_stop and should_stop():
            raise DownloadStopped

    dest_dir.mkdir(parents=True, exist_ok=True)
    stem = stem or uuid.uuid4().hex
    progress = _Progress(on_progress) if on_progress else None
    options = {
        **ydl_options(str(dest_dir / f"{stem}.%(ext)s")),
        "quiet": True,
        "noprogress": True,
        "logger": _YtdlpLog(progress.message if progress else None),
        "socket_timeout": 30,
    }
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            # Read the video first to know the size of what will be downloaded, then download it.
            if progress:
                progress.start()
            info = ydl.extract_info(url, download=False)
            check_stop()
            ydl.add_progress_hook(check_stop)
            if progress:
                progress.read(info)
                ydl.add_progress_hook(progress.hook)
                ydl.add_postprocessor_hook(progress.postprocessor_hook)
            info = ydl.process_ie_result(info, download=True)
        path = Path(info["requested_downloads"][0]["filepath"])
        size = path.stat().st_size
    except yt_dlp.utils.DownloadError as exc:
        remove_download(dest_dir, stem)
        raise _download_error(exc) from None
    except BaseException:
        remove_download(dest_dir, stem)
        raise
    return DownloadedVideo(path=path, size=size, resolution=_resolution(info))


def remove_download(dest_dir: Path, stem: str) -> None:
    """Deletes a download, its part files and its poster. A file still open elsewhere is left (Windows refuses)."""
    for leftover in dest_dir.glob(f"{stem}.*"):  # stem.mp4, stem.f137.mp4.part, stem.jpg, ...
        try:
            leftover.unlink(missing_ok=True)
        except OSError:
            _log.warning("Couldn't delete %s.", leftover)


def make_poster(video: Path, poster: Path, at_seconds: float) -> bool:
    """Saves one frame of the video, at_seconds in, as a JPEG 360 px high: the still on its card. The first frame when
    the video is shorter. False when ffmpeg is missing or can't read the video."""
    ffmpeg = find_ffmpeg()
    if ffmpeg is None or not video.is_file():
        return False
    partial = poster.with_name(f"{poster.stem}.part{poster.suffix}")
    for at in (at_seconds, 0.0) if at_seconds > 0 else (0.0,):
        command = [ffmpeg, "-y", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(video),
                   "-frames:v", "1", "-vf", "scale=-2:360", "-q:v", "4", str(partial)]
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as exc:
            _log.warning("Couldn't make a poster for %s: %s", video.name, exc)
            partial.unlink(missing_ok=True)
            return False
        if partial.is_file() and partial.stat().st_size > 0:
            partial.replace(poster)
            return True
    partial.unlink(missing_ok=True)
    return False
