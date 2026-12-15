"""Downloads a video from YouTube with yt-dlp (https://github.com/yt-dlp/yt-dlp), to test downloads outside the app.
Uses the same settings as Save on the Video Agent page (video_agent/downloader.py).

Run from backend/:
    python -m scripts.download_youtube_video "https://www.youtube.com/watch?v=VIDEO_ID"
    python -m scripts.download_youtube_video "https://youtu.be/VIDEO_ID" --info   # details only, no download

Files are saved in backend/data/youtube_downloads/ (git-ignored), named "<title> [<video id>].mp4".
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yt_dlp

from research_agent.config import BACKEND_DIR
from video_agent.downloader import has_ffmpeg, ydl_options

DOWNLOAD_DIR = BACKEND_DIR / "data" / "youtube_downloads"
NAME_TEMPLATE = "%(title).100B [%(id)s].%(ext)s"


def show_info(url: str) -> None:
    with yt_dlp.YoutubeDL({**ydl_options(str(DOWNLOAD_DIR / NAME_TEMPLATE)), "quiet": True}) as ydl:
        info = ydl.extract_info(url, download=False)
    print(f"Title:       {info.get('title')}")
    print(f"Channel:     {info.get('channel')}")
    print(f"Uploaded:    {info.get('upload_date')}")
    print(f"Length:      {info.get('duration_string')}")
    print(f"Visibility:  {info.get('availability')}")
    print(f"Would fetch: {info.get('format')} ({info.get('ext')})")


def download(url: str, out_dir: Path = DOWNLOAD_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    with yt_dlp.YoutubeDL(ydl_options(str(out_dir / NAME_TEMPLATE))) as ydl:
        info = ydl.extract_info(url, download=True)
    return Path(info["requested_downloads"][0]["filepath"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download a YouTube video with yt-dlp.")
    parser.add_argument("url", help="The video's YouTube link")
    parser.add_argument("--info", action="store_true", help="Show the video's details and the format, no download")
    parser.add_argument("--out", type=Path, default=DOWNLOAD_DIR, help=f"Folder to save in (default {DOWNLOAD_DIR})")
    args = parser.parse_args()

    if not has_ffmpeg():
        print("Note: ffmpeg not found, so the best single file is downloaded (usually 360p on YouTube).\n")
    try:
        if args.info:
            show_info(args.url)
        else:
            print(f"\nSaved: {download(args.url, args.out)}")
    except yt_dlp.utils.DownloadError:
        sys.exit(1)  # yt-dlp has already printed the reason
