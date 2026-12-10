"""The process log (research_agent/trace.py) used by the Video Agent and the Research Agent. Files go to pytest's
temporary folder only."""
from __future__ import annotations

import threading
from unittest.mock import patch

from research_agent import trace


def test_nothing_is_written_without_an_open_log():
    assert trace.enabled() is False
    trace.log("goes nowhere")  # no error, no file
    assert trace.once("anything") is False


def test_two_runs_at_the_same_time_keep_their_own_lines(tmp_path):
    """A research run and a Video Agent run in two request threads: each file gets only its own run's lines."""
    ready = threading.Barrier(2)

    def run(name: str):
        with trace.run_log(tmp_path, name):
            ready.wait()  # both logs are open now
            for i in range(50):
                trace.log("%s line %d", name, i)
            ready.wait()

    threads = [threading.Thread(target=run, args=(n,)) for n in ("research", "video")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    research = (tmp_path / "research.log").read_text(encoding="utf-8")
    video = (tmp_path / "video.log").read_text(encoding="utf-8")
    assert research.count("research line") == 50 and "video line" not in research
    assert video.count("video line") == 50 and "research line" not in video


def test_long_texts_are_shown_once_per_run(tmp_path):
    for stem in ("first", "second"):
        with trace.run_log(tmp_path, stem):
            assert trace.once("prompt") is True
            assert trace.once("prompt") is False


def test_each_run_gets_a_new_file_even_in_the_same_second(tmp_path):
    with trace.run_log(tmp_path, "research_20261208_101500_IT_current") as first:
        trace.log("first run")
    with trace.run_log(tmp_path, "research_20261208_101500_IT_current") as second:
        trace.log("second run")
    assert first.name == "research_20261208_101500_IT_current.log"
    assert second.name == "research_20261208_101500_IT_current_2.log"
    assert "second run" not in first.read_text(encoding="utf-8")


def test_a_log_that_cannot_be_created_lets_the_run_go_on(tmp_path):
    def broken(path):
        raise OSError("disk full")

    with patch.object(trace, "to_file", broken), trace.run_log(tmp_path, "x") as path:
        trace.log("still fine")
    assert path is None


def test_file_names_are_safe():
    stem = trace.file_stem("research", "IT / Cloud", "current")
    assert stem.startswith("research_") and stem.endswith("_IT_Cloud_current") and "/" not in stem
