"""The one-off re-check of the videos already kept (scripts/recheck_kept_videos.py): which ids may be removed.
Pure logic; no database, network or model."""
from __future__ import annotations

from scripts.recheck_kept_videos import removable


def test_only_kept_videos_that_were_not_downloaded_may_be_removed():
    ok, refused = removable([25, 15, 99, 25, 26], kept_ids={13, 15, 25, 26}, downloaded={13, 15})
    assert ok == [25, 26]  # each once, in the order given
    assert refused == ["15: downloaded (Saved videos page), so it stays", "99: not a kept video of this industry"]


def test_nothing_asked_nothing_removed():
    assert removable([], kept_ids={1}, downloaded=set()) == ([], [])
