"""Where a run of the Research Agent or the Video Agent is, for whoever is listening.

The Assistant (backend/agent/tools/research.py and videos.py) listens while it runs one of them, so the chat shows each
step as it starts, and its Stop button ends the run at the next one: the listener raises RunStopped. Nothing of a
stopped research run is saved; a stopped Video Agent run keeps the videos it had already saved. When no one listens
(the agents' own pages, the command line), nothing happens.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

Listener = Callable[[str, str], None]  # (the step's short name, what people read)
NoteListener = Callable[[str], None]  # what came out of the step that is running

_listener: ContextVar[Listener | None] = ContextVar("research_progress_listener", default=None)
_note_listener: ContextVar[NoteListener | None] = ContextVar("research_progress_note_listener", default=None)


class RunStopped(Exception):
    """The person stopped the run."""


class ResearchStopped(RunStopped):
    """The person stopped the research before it saved anything."""


@contextmanager
def listen(listener: Listener, on_note: NoteListener | None = None) -> Iterator[None]:
    """Call `listener` at every step of a run made inside the block (on this thread), and `on_note` with what came
    out of a step."""
    token, note_token = _listener.set(listener), _note_listener.set(on_note)
    try:
        yield
    finally:
        _note_listener.reset(note_token)
        _listener.reset(token)


def step(name: str, text: str) -> None:
    """A step starts now. Called where nothing else catches an exception, so a listener can stop the run here."""
    listener = _listener.get()
    if listener is not None:
        listener(name, text)


def note(text: str) -> None:
    """What came out of the step that is running, in a few words."""
    listener = _note_listener.get()
    if listener is not None:
        listener(text)
