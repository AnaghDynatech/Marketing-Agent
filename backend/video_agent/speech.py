"""What is said in a YouTube video, from its sound: the fallback for when YouTube's subtitles can't be read (YouTube
refuses subtitle requests from this computer for a while after many of them, or the video has no subtitles).

yt-dlp downloads only the video's sound into a temporary folder. That comes from YouTube's media servers, not its
subtitle service, so a subtitle block doesn't stop it (checked 18 Dec 2026: subtitles refused with HTTP 429 while
the sound of a 2:12 video, 2.1 MB, downloaded in 3.5 s). An Azure OpenAI speech-to-text deployment
(gpt-4o-mini-transcribe, gpt-4o-transcribe or whisper) turns it into text, and the sound file is deleted straight
after. Nothing is kept here; video_agent/transcripts.py stores the text.

Set up in backend/.env (read as it is now, so it works without a restart):
  AZURE_OPENAI_TRANSCRIBE_DEPLOYMENT  the speech-to-text deployment's name; without it the fallback is off
  AZURE_OPENAI_TRANSCRIBE_ENDPOINT    optional, default AZURE_OPENAI_ENDPOINT (the resource's ".../openai/v1" link)
  AZURE_OPENAI_TRANSCRIBE_API_KEY     optional, default AZURE_OPENAI_API_KEY
"""
from __future__ import annotations

import logging
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import openai
import yt_dlp
from dotenv import dotenv_values
from openai import OpenAI

from app.db.session import BACKEND_DIR
from research_agent.fetchers._http import FetchError

from . import downloader

logger = logging.getLogger(__name__)

DEPLOYMENT_ENV = "AZURE_OPENAI_TRANSCRIBE_DEPLOYMENT"
ENDPOINT_ENV = "AZURE_OPENAI_TRANSCRIBE_ENDPOINT"
API_KEY_ENV = "AZURE_OPENAI_TRANSCRIBE_API_KEY"
MAX_BYTES = 25 * 1024 * 1024  # the speech-to-text API's file limit
MAX_SECONDS = 20 * 60  # longer videos are not turned into text (the Video Agent's are 3 minutes at most)
TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class SpeechConfig:
    endpoint: str
    api_key: str
    deployment: str


def config() -> SpeechConfig | None:
    """The speech-to-text settings, or None when no deployment is set (the fallback is off). A variable set in the
    environment wins over backend/.env, even when it is empty (the tests switch the fallback off that way)."""
    file = dotenv_values(BACKEND_DIR / ".env")

    def value(name: str) -> str:
        return (os.environ[name] if name in os.environ else file.get(name) or "").strip()

    deployment = value(DEPLOYMENT_ENV)
    endpoint = value(ENDPOINT_ENV) or value("AZURE_OPENAI_ENDPOINT")
    api_key = value(API_KEY_ENV) or value("AZURE_OPENAI_API_KEY")
    if not (deployment and endpoint and api_key):
        return None
    return SpeechConfig(endpoint, api_key, deployment)


def enabled() -> bool:
    return config() is not None


def _download_sound(url: str, folder: Path) -> Path:
    """The video's sound only, as YouTube has it (m4a when it can); no ffmpeg needed."""
    options = {
        **downloader.ydl_options(str(folder / "sound.%(ext)s"), ffmpeg=False),
        "format": "ba[ext=m4a]/ba[ext=webm]/ba",
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "socket_timeout": 30,
    }
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)
            seconds = info.get("duration") or 0
            if seconds > MAX_SECONDS:
                raise FetchError(f"the video is too long to turn into text ({seconds // 60} minutes)")
            info = ydl.process_ie_result(info, download=True)
    except yt_dlp.utils.DownloadError as exc:
        raise FetchError(f"its sound couldn't be downloaded: {downloader._download_error(exc)}") from None
    return Path(info["requested_downloads"][0]["filepath"])


def transcribe(url: str) -> str:
    """What is said in the video, as text ("" when nothing is said). Raises FetchError with a plain sentence when the
    fallback is off, or the sound couldn't be downloaded or turned into text this time."""
    settings = config()
    if settings is None:
        raise FetchError(f"speech-to-text isn't set up ({DEPLOYMENT_ENV} in backend/.env)")
    try:
        return _transcribe(url, settings)
    except FetchError:
        raise
    except Exception as exc:  # anything unexpected (a file or yt-dlp error) is a failed try, not a crash
        logger.exception("Speech-to-text of %s failed", url)
        raise FetchError(f"its sound couldn't be turned into text ({type(exc).__name__})") from exc


def _transcribe(url: str, settings: SpeechConfig) -> str:
    with tempfile.TemporaryDirectory(prefix="video_sound_") as folder:
        path = _download_sound(url, Path(folder))
        size = path.stat().st_size
        if size > MAX_BYTES:
            raise FetchError(f"its sound is larger than the speech-to-text limit ({size // (1024 * 1024)} MB)")
        client = OpenAI(base_url=settings.endpoint, api_key=settings.api_key, timeout=TIMEOUT_SECONDS)
        try:
            with path.open("rb") as sound:
                result = client.audio.transcriptions.create(model=settings.deployment, file=sound)
        except openai.OpenAIError as exc:
            first_line = next((line.strip() for line in str(exc).splitlines() if line.strip()), type(exc).__name__)
            raise FetchError(f"speech-to-text failed: {first_line}") from exc
    text = result if isinstance(result, str) else getattr(result, "text", "")
    return (text or "").strip()
