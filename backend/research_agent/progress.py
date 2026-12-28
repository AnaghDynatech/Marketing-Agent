"""Where a research run is, for whoever is listening.

The Assistant (backend/agent/tools/research.py) listens while it runs the Research Agent, so the chat shows each step
as it starts, and its Stop button ends the run at the next one: the listener raises ResearchStopped, and nothing of a
stopped run is saved. When no one listens (the Research Agent page, the command line), nothing happens.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

Listener = Callable[[str, str], None]  # (the step's short name, what people read)

_listener: ContextVar[Listener | None] = ContextVar("research_progress_listener", default=None)


class ResearchStopped(Exception):
    """The person stopped the run before it saved anything."""


@contextmanager
def listen(listener: Listener) -> Iterator[None]:
    """Call `listener` at every step of a run made inside the block (on this thread)."""
    token = _listener.set(listener)
    try:
        yield
    finally:
        _listener.reset(token)


def step(name: str, text: str) -> None:
    """A step starts now. Called where nothing else catches an exception, so a listener can stop the run here."""
    listener = _listener.get()
    if listener is not None:
        listener(name, text)
