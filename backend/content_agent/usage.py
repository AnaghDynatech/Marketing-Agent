"""Token usage of the content pipeline's model calls, for whoever is listening.

The Assistant (backend/agent) listens while one of its tools runs a pipeline step (making or editing a post), so a
reply's cost includes the posts it made. When no one listens, nothing is recorded: the Content page works as before.
"""
from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

log = logging.getLogger(__name__)

_calls: ContextVar[list[dict[str, Any]] | None] = ContextVar("content_usage_calls", default=None)


@contextmanager
def collect() -> Iterator[list[dict[str, Any]]]:
    """Collect the usage of every pipeline model call made inside the block (on this thread)."""
    calls: list[dict[str, Any]] = []
    token = _calls.set(calls)
    try:
        yield calls
    finally:
        _calls.reset(token)


def record(response: Any, purpose: str, model: str = "") -> None:
    """Note one model response's token usage, if someone is collecting. Never fails the pipeline. `model`: its name,
    for a response that doesn't say it (an image)."""
    calls = _calls.get()
    if calls is None:
        return
    try:
        usage = getattr(response, "usage", None)
        if usage is None:
            return
        details = getattr(usage, "input_tokens_details", None)
        calls.append(
            {
                "purpose": purpose,
                "model": str(getattr(response, "model", "") or model),
                "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
                "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
                "cached_tokens": int(getattr(details, "cached_tokens", 0) or 0) if details is not None else 0,
            }
        )
    except Exception:  # noqa: BLE001 - counting is never worth failing a post for
        log.exception("Could not record the usage of a %s call", purpose)
