"""Where the writing of a post is, for whoever is listening.

The Assistant (backend/agent/tools/posts.py) listens while it makes a post or a fresh version: the chat shows each step
as it starts, with what came out of it, and keeps the list with the chat, so it can be opened later. When no one
listens (the Content page), nothing happens. Like research_agent/progress.py, but a listener never stops the work.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

log = logging.getLogger(__name__)

OnStep = Callable[[str, str], None]  # (the step's short name, what people read)
OnNote = Callable[[str], None]       # what came out of the step that is running

_listener: ContextVar[tuple[OnStep, OnNote] | None] = ContextVar("content_progress_listener", default=None)


@contextmanager
def listen(on_step: OnStep, on_note: OnNote) -> Iterator[None]:
    """Follow every step of the writing done inside the block (on this thread)."""
    token = _listener.set((on_step, on_note))
    try:
        yield
    finally:
        _listener.reset(token)


def _tell(which: int, *args: str) -> None:
    listener = _listener.get()
    if listener is None:
        return
    try:
        listener[which](*args)
    except Exception:  # noqa: BLE001 - showing a step is never worth failing a post for
        log.exception("Could not show a step of the writing")


def step(name: str, text: str) -> None:
    """A step starts now."""
    _tell(0, name, text)


def note(text: str) -> None:
    """What came out of the step that is running, in a few words."""
    _tell(1, text)


def count(n: int, one: str, many: str | None = None) -> str:
    """"1 point", "3 points"."""
    return f"{n} {one if n == 1 else many or one + 's'}"


def listed(names: list[str]) -> str:
    """"a", "a and b", "a, b and c"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}" if names else ""
