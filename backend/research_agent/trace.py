"""A step-by-step process log of one agent run. The Video Agent and the Research Agent open a new file for every run
(`run_log`); the agents and the scope judge write to it with `trace.log(...)`.

A log file belongs to the thread that opened it, so a run's lines never end up in another run's file, even when two
runs (say a research run and a Video Agent run) happen at the same time. Lines written from other threads (workers of
a thread pool) are not logged: the agents log from their run's own thread. While no file is open for the current
thread nothing is written, and `trace.enabled()` lets code skip building long log text.
"""
from __future__ import annotations

import contextlib
import logging
import re
import textwrap
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

_logger = logging.getLogger("agent_trace")
_logger.propagate = False  # only ever goes to the run's file, never to the server console
_logger.setLevel(logging.INFO)  # each run's file keeps only its own thread's lines (see to_file)

_problems = logging.getLogger(__name__)  # problems with the log file itself go to the server log
_lock = threading.Lock()
_shown: dict[int, set[str]] = {}  # per thread with an open log: the long texts already shown in it


def enabled() -> bool:
    return threading.get_ident() in _shown


def log(message: str, *args: Any) -> None:
    if enabled():
        _logger.info(message, *args)


def once(key: str) -> bool:
    """True the first time `key` is seen in this run's log (for long texts such as prompts, shown once per run)."""
    shown = _shown.get(threading.get_ident())
    if shown is None or key in shown:
        return False
    shown.add(key)
    return True


def indent(text: str, prefix: str = "      ") -> str:
    return textwrap.indent(text.strip("\n"), prefix)


def usage_text(response: Any) -> str:
    """'812 tokens in, 95 out (64 of them reasoning)' from a Responses API answer, when the API reports it."""
    usage = getattr(response, "usage", None)
    tokens_in = getattr(usage, "input_tokens", None)
    tokens_out = getattr(usage, "output_tokens", None)
    if not isinstance(tokens_in, int) or not isinstance(tokens_out, int):
        return "token use not reported"
    reasoning = getattr(getattr(usage, "output_tokens_details", None), "reasoning_tokens", None)
    extra = f" ({reasoning} of them reasoning)" if isinstance(reasoning, int) and reasoning else ""
    return f"{tokens_in:,} tokens in, {tokens_out:,} out{extra}"


def file_stem(prefix: str, *parts: str) -> str:
    """'video_agent_20261208_171144_IT': the prefix, the local time and the parts, safe for a file name."""
    safe = [re.sub(r"[^A-Za-z0-9_-]+", "_", p) or "x" for p in parts]
    return "_".join([prefix, datetime.now().strftime("%Y%m%d_%H%M%S"), *safe])


@contextlib.contextmanager
def to_file(path: Path):
    """Writes every trace line of the current thread to `path` until the block ends."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d  %(message)s", "%H:%M:%S"))
    thread = threading.get_ident()
    handler.addFilter(lambda record: record.thread == thread)
    with _lock:
        _shown[thread] = set()
        _logger.addHandler(handler)
    try:
        yield path
    finally:
        with _lock:
            _logger.removeHandler(handler)
            _shown.pop(thread, None)
        handler.close()


@contextlib.contextmanager
def run_log(directory: Path, stem: str):
    """A new log file for this run, `directory/<stem>.log` (`<stem>_2.log`... when two runs start in the same second),
    open while the block runs. Yields its path, or None when it can't be created: the run goes on without it."""
    path: Path | None = directory / f"{stem}.log"
    n = 1
    while path.exists():
        n += 1
        path = directory / f"{stem}_{n}.log"
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(to_file(path))
        except OSError as exc:
            _problems.warning("The process log %s couldn't be created (%s); the run goes on without it.", path, exc)
            path = None
        yield path
