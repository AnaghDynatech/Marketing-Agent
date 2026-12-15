"""Save on the Video Agent page: the yt-dlp download (video_agent/downloader.py) and the links that play a saved video
(app/video_saves.py).

yt-dlp is replaced by a fake: nothing is downloaded and YouTube is never called. No database is used.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yt_dlp

from app import auth, video_saves
from video_agent import downloader
from video_agent.downloader import DownloadStopped, VideoDownloadError, download_video, ydl_options

URL = "https://www.youtube.com/watch?v=abcdefghijk"


class FakeYoutubeDL:
    """Reads the video (two streams: 3000 bytes of video, 1000 of sound), then writes them as yt-dlp would, reporting
    progress, or fails like yt-dlp."""

    error: str | None = None
    width, height = 1080, 1920
    sizes_known = True
    seen_options: dict = {}

    def __init__(self, options: dict):
        FakeYoutubeDL.seen_options = options
        self.template = options["outtmpl"]
        self.logger = options["logger"]
        self.hooks = []
        self.pp_hooks = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def add_progress_hook(self, hook):
        self.hooks.append(hook)

    def add_postprocessor_hook(self, hook):
        self.pp_hooks.append(hook)

    def extract_info(self, url: str, download: bool) -> dict:
        assert url == URL and not download
        for step in ("Extracting URL", "Downloading webpage", "Downloading player API JSON"):
            self.logger.debug(f"[youtube] abcdefghijk: {step}")
        sizes = (3000, 1000) if self.sizes_known else (None, None)
        return {"width": self.width, "height": self.height,
                "requested_formats": [{"filesize": sizes[0]}, {"filesize_approx": sizes[1]}]}

    def process_ie_result(self, info: dict, download: bool) -> dict:
        assert download
        for name, size in (("f1.mp4.part", 3000), ("f2.m4a.part", 1000)):
            part = Path(self.template.replace("%(ext)s", name))
            part.write_bytes(b"p")
            for done in (size // 2, size):
                for hook in self.hooks:
                    hook({"status": "downloading" if done < size else "finished", "filename": str(part),
                          "downloaded_bytes": done, "total_bytes": size})
            if self.error:
                raise yt_dlp.utils.DownloadError(self.error)
        self.logger.debug("[download] Download completed")  # not a step: the video is read by now
        for hook in self.pp_hooks:
            hook({"postprocessor": "Merger", "status": "started"})
        for part in Path(self.template).parent.glob("*.part"):
            part.unlink()
        path = Path(self.template.replace("%(ext)s", "mp4"))
        path.write_bytes(b"x" * 2048)
        return {**info, "requested_downloads": [{"filepath": str(path)}]}


@pytest.fixture
def fake_ydl(monkeypatch):
    monkeypatch.setattr(downloader.yt_dlp, "YoutubeDL", FakeYoutubeDL)
    FakeYoutubeDL.error = None
    FakeYoutubeDL.width, FakeYoutubeDL.height = 1080, 1920
    FakeYoutubeDL.sizes_known = True
    return FakeYoutubeDL


def test_with_ffmpeg_the_highest_resolution_original_stream_is_joined_into_an_mp4():
    options = ydl_options("out.%(ext)s", ffmpeg=True)
    assert options["format"] == "bv*[format_id!*=-sr]+ba/b"  # never YouTube's AI-upscaled copy
    sort = options["format_sort"]
    # Codec preferences come after the resolution, so H.264 never costs resolution (YouTube has no 4K in H.264).
    assert sort.index("res") < sort.index("vcodec:h264") and "acodec:aac" in sort
    assert options["merge_output_format"] == "mp4"
    assert options["noplaylist"] is True
    assert set(options["js_runtimes"]) == {"deno", "node"}


def test_without_ffmpeg_one_file_with_video_and_sound_is_downloaded():
    options = ydl_options("out.%(ext)s", ffmpeg=False)
    assert options["format"] == "b[ext=mp4]/b" and "ffmpeg_location" not in options


def test_ffmpeg_found_off_this_process_path_is_handed_to_yt_dlp(monkeypatch):
    # Installed after the API's terminal opened: not on its PATH, but on Windows' PATH now.
    monkeypatch.setattr(downloader.shutil, "which", lambda name, path=None: "C:/tools/ffmpeg.exe" if path else None)
    monkeypatch.setattr(downloader.sys, "platform", "win32")
    monkeypatch.setattr(downloader, "_registry_path", lambda: "C:/tools")
    options = ydl_options("out.%(ext)s")
    assert options["ffmpeg_location"] == "C:/tools/ffmpeg.exe"
    assert options["format"] == "bv*[format_id!*=-sr]+ba/b"


def test_a_download_gives_the_file_its_size_and_its_quality(tmp_path, fake_ydl):
    saved = download_video(URL, tmp_path, stem="abc")
    assert saved.path == tmp_path / "abc.mp4"
    assert saved.size == 2048
    assert saved.resolution == 1080  # a vertical Short is 1080p, not 1920p
    assert [p.name for p in tmp_path.iterdir()] == ["abc.mp4"]
    assert fake_ydl.seen_options["quiet"] is True


def test_progress_climbs_through_reading_downloading_and_joining(tmp_path, fake_ydl):
    seen = []
    download_video(URL, tmp_path, on_progress=seen.append)
    assert [(p.stage, p.percent) for p in seen] == [
        ("preparing", 0), ("preparing", 1), ("preparing", 2), ("preparing", 3),  # a point per step yt-dlp logs
        ("downloading", 8),  # read: the sizes and the quality are known
        ("downloading", 41), ("downloading", 74), ("downloading", 85), ("downloading", 96),  # video and sound bytes
        ("finishing", 97),  # ffmpeg joins them; 99 (recording) and 100 (done) are the caller's
    ]
    assert [(p.downloaded_bytes, p.total_bytes) for p in seen[4:9]] == [
        (0, 4000), (1500, 4000), (3000, 4000), (3500, 4000), (4000, 4000)
    ]
    assert {p.resolution for p in seen[4:]} == {1080} and seen[0].resolution is None


def test_progress_without_known_sizes_follows_each_stream_and_never_goes_down(tmp_path, fake_ydl):
    fake_ydl.sizes_known = False
    seen = []
    download_video(URL, tmp_path, on_progress=seen.append)
    percents = [p.percent for p in seen]
    assert percents == sorted(percents) and percents[-1] == 97
    assert all(p.total_bytes is None for p in seen)


def test_reading_counts_at_most_its_share_however_many_steps_it_logs(tmp_path, fake_ydl, monkeypatch):
    real = FakeYoutubeDL.extract_info

    def chatty(self, url, download):
        for _ in range(20):
            self.logger.debug("[youtube] abcdefghijk: Downloading something")
        return real(self, url, download)

    monkeypatch.setattr(FakeYoutubeDL, "extract_info", chatty)
    seen = []
    download_video(URL, tmp_path, on_progress=seen.append)
    assert max(p.percent for p in seen if p.stage == "preparing") == downloader.READ_SHARE


def test_an_unknown_size_leaves_the_quality_unknown(tmp_path, fake_ydl):
    fake_ydl.width = fake_ydl.height = None
    assert download_video(URL, tmp_path).resolution is None


def test_a_refused_download_says_youtubes_reason_and_leaves_no_files(tmp_path, fake_ydl):
    fake_ydl.error = "\x1b[0;31mERROR:\x1b[0m [youtube] abcdefghijk: Private video. Sign in if you've been granted access"
    with pytest.raises(VideoDownloadError) as caught:
        download_video(URL, tmp_path)
    assert str(caught.value) == "Private video. Sign in if you've been granted access"
    assert list(tmp_path.iterdir()) == []


def test_a_network_failure_is_said_plainly_without_the_connection_details(tmp_path, fake_ydl):
    fake_ydl.error = (
        "\x1b[0;31mERROR:\x1b[0m [download] Got error: (<HTTPSConnection(host='rr1---sn-x.googlevideo.com', port=443) "
        "at 0x1964e21f4d0>, 'Connection to rr1---sn-x.googlevideo.com timed out. (connect timeout=30.0)')"
    )
    with pytest.raises(VideoDownloadError) as caught:
        download_video(URL, tmp_path)
    assert caught.value.network
    assert str(caught.value) == "the connection to YouTube timed out"
    assert list(tmp_path.iterdir()) == []


def test_a_deleted_save_stops_its_download_and_leaves_no_files(tmp_path, fake_ydl):
    checks = []

    def should_stop() -> bool:
        checks.append(1)
        return len(checks) > 2  # deleted while the first stream downloads

    with pytest.raises(DownloadStopped):
        download_video(URL, tmp_path, should_stop=should_stop)
    assert list(tmp_path.iterdir()) == []


def test_a_save_deleted_before_its_download_starts_never_downloads(tmp_path, fake_ydl, monkeypatch):
    monkeypatch.setattr(FakeYoutubeDL, "process_ie_result", lambda *a, **k: pytest.fail("downloaded"))
    with pytest.raises(DownloadStopped):
        download_video(URL, tmp_path, should_stop=lambda: True)
    assert list(tmp_path.iterdir()) == []


def test_removing_a_save_deletes_its_video_and_poster_only(tmp_path):
    for name in ("abc.mp4", "abc.jpg", "abc.f1.mp4.part", "abcd.mp4", "xyz.mp4"):
        (tmp_path / name).write_bytes(b"x")
    downloader.remove_download(tmp_path, "abc")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["abcd.mp4", "xyz.mp4"]


@pytest.fixture
def secret(monkeypatch):
    monkeypatch.setattr(auth, "_SECRET_KEY", "test-secret-not-real")


def test_a_preview_link_opens_only_its_own_saved_video(secret):
    links = video_saves.file_links(5)
    key = links["preview_url"].split("key=")[1]
    assert links["download_url"] == f"{links['preview_url']}&download=1"
    assert video_saves.link_is_valid(5, key)
    assert not video_saves.link_is_valid(6, key)
    assert not video_saves.link_is_valid(5, key + "x")


def test_a_sign_in_token_is_not_a_preview_link_and_a_preview_link_expires(secret, monkeypatch):
    assert not video_saves.link_is_valid(5, auth.create_token(5))
    key = video_saves.file_links(5)["preview_url"].split("key=")[1]
    monkeypatch.setattr(video_saves, "LINK_MAX_AGE_SECONDS", -1)
    assert not video_saves.link_is_valid(5, key)


def test_a_poster_link_names_its_own_file_and_changes_when_the_video_is_saved_again(secret, tmp_path, monkeypatch):
    monkeypatch.setattr(video_saves, "SAVED_VIDEO_ROOT", tmp_path)
    (tmp_path / "abc.jpg").write_bytes(b"jpeg")
    link = video_saves.poster_link(5, "abc.mp4", 120)
    key = link.split("key=")[1]
    assert link.startswith("/videos/saved/5/poster?key=")
    assert video_saves.poster_link(5, "abc.mp4", 120) == link  # stable, so the browser caches it
    assert video_saves.poster_link(5, "def.mp4", 120) != link
    assert video_saves.poster_for(5, key) == tmp_path / "abc.jpg"
    assert video_saves.poster_for(6, key) is None
    assert video_saves.poster_for(5, key + "x") is None
    assert video_saves.poster_for(5, video_saves.file_links(5)["preview_url"].split("key=")[1]) is None


def test_a_poster_is_taken_a_quarter_in_past_the_opening_title():
    assert video_saves.poster_at(120) == 30
    assert video_saves.poster_at(2) == 1.0
    assert video_saves.poster_at(None) == 1.0
