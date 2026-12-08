"""A step-by-step process log of one agent run, written to a file only while one is attached (the Video Agent attaches
a new file for every run; see video_agent/agent.py `_process_log`).

Agents and the scope judge write to it with `trace.log(...)`. While no file is attached nothing is written, and
`trace.enabled()` lets code skip building long log text.
"""
from __future__ import annotations

import contextlib
import logging
import textwrap
from pathlib import Path
from typing import Any

_logger = logging.getLogger("agent_trace")
_logger.propagate = False  # only ever goes to the run's file, never to the server console
_logger.setLevel(logging.WARNING)  # off: the INFO lines below are dropped

_shown: set[str] = set()


def enabled() -> bool:
    return _logger.isEnabledFor(logging.INFO)


def log(message: str, *args: Any) -> None:
    _logger.info(message, *args)


def once(key: str) -> bool:
    """True the first time `key` is seen in this log (for long texts such as prompts, shown once per run)."""
    if key in _shown:
        return False
    _shown.add(key)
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


@contextlib.contextmanager
def to_file(path: Path):
    """Writes every trace line to `path` until the block ends."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d  %(message)s", "%H:%M:%S"))
    _shown.clear()
    _logger.addHandler(handler)
    _logger.setLevel(logging.INFO)
    try:
        yield path
    finally:
        _logger.setLevel(logging.WARNING)
        _logger.removeHandler(handler)
        handler.close()
