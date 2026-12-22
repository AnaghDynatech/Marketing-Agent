"""Runs: each agent turn works in a background thread of this API process (ported from Docupilot's
fd_agent/agent/runs.py, which uses asyncio).

The thread appends events ("Searching posts…", text as it is written, questions, done) to an in-memory buffer. The
browser reads the buffer as a live stream and can re-attach to it after a reload (events are numbered, so it asks only
for the ones it missed). Closing the tab does not stop the run; Stop does. The run's messages are saved in the database
as they happen, so its result survives even when its live view is gone.

One process only: a browser that reconnects to another server process can't re-attach (the run still finishes and is
saved). Finished runs are kept here for FINISHED_RETENTION_SECONDS.
"""
from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

FINISHED_RETENTION_SECONDS = 15 * 60


class RunBusy(Exception):
    """A reply is already being written in this chat."""


@dataclass
class RunHandle:
    id: int
    conversation_id: int
    user_id: int
    events: list[dict[str, Any]] = field(default_factory=list)
    done: bool = False
    cancelled: bool = False
    status: str = "running"
    finished_at: float = 0.0
    thread: threading.Thread | None = None
    _cond: threading.Condition = field(default_factory=threading.Condition)

    def emit(self, type_: str, **data: Any) -> None:
        with self._cond:
            self.events.append({"type": type_, **data})
            self._cond.notify_all()

    def finish(self, status: str) -> None:
        with self._cond:
            self.status = status
            self.done = True
            self.finished_at = time.time()
            self._cond.notify_all()

    def events_after(self, after: int) -> tuple[list[dict[str, Any]], bool]:
        """The events from number `after` on (a copy) and whether the run has finished. Never waits."""
        with self._cond:
            return list(self.events[max(after, 0):]), self.done

    def wait(self, after: int, timeout: float) -> bool:
        """Wait until there are events past `after` or the run finished; True if there is something new."""
        with self._cond:
            return self._cond.wait_for(lambda: len(self.events) > after or self.done, timeout=timeout)

    def join(self, timeout: float | None = None) -> None:
        if self.thread is not None:
            self.thread.join(timeout)


class RunManager:
    def __init__(self) -> None:
        self.runs: dict[int, RunHandle] = {}
        self.active: dict[int, int] = {}  # conversation id -> run id
        self._lock = threading.Lock()

    def _gc(self) -> None:
        now = time.time()
        for rid in [r for r, h in self.runs.items() if h.done and now - h.finished_at > FINISHED_RETENTION_SECONDS]:
            self.runs.pop(rid, None)

    def active_run(self, conversation_id: int) -> RunHandle | None:
        with self._lock:
            rid = self.active.get(conversation_id)
            h = self.runs.get(rid) if rid is not None else None
            return h if h is not None and not h.done else None

    def get(self, run_id: int) -> RunHandle | None:
        with self._lock:
            return self.runs.get(run_id)

    def start(self, run_id: int, conversation_id: int, user_id: int, target: Callable[[RunHandle], None]) -> RunHandle:
        with self._lock:
            self._gc()
            rid = self.active.get(conversation_id)
            current = self.runs.get(rid) if rid is not None else None
            if current is not None and not current.done:
                raise RunBusy("A reply is already being written in this chat.")
            handle = RunHandle(id=run_id, conversation_id=conversation_id, user_id=user_id)
            self.runs[run_id] = handle
            self.active[conversation_id] = run_id

        def _work() -> None:
            try:
                target(handle)
            except Exception as e:  # last-resort guard; the loop handles its own errors
                handle.emit("error", message=f"Unexpected error: {e}")
                handle.finish("error")
            finally:
                if not handle.done:
                    handle.finish("done")
                with self._lock:
                    if self.active.get(conversation_id) == handle.id:
                        self.active.pop(conversation_id, None)

        handle.thread = threading.Thread(target=_work, name=f"assistant-run-{run_id}", daemon=True)
        handle.thread.start()
        return handle

    def cancel(self, conversation_id: int) -> bool:
        h = self.active_run(conversation_id)
        if h is None:
            return False
        h.cancelled = True
        return True


run_manager = RunManager()


def sse_format(idx: int, event: dict[str, Any]) -> str:
    data = json.dumps(event, ensure_ascii=False, default=str)
    head = f"id: {idx}\n" if idx >= 0 else ""
    return f"{head}event: {event.get('type', 'message')}\ndata: {data}\n\n"
