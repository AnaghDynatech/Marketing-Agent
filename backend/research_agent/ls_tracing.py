"""LangSmith tracing for the Research Agent (optional; the process log in trace.py is always written).

On when LANGSMITH_TRACING is true and LANGSMITH_API_KEY is set in backend/.env (a "Tracing Only" key is enough) and
the langsmith package is installed. Then every research run is one trace in the LangSmith project
LANGSMITH_PROJECT (default "Marketing Agent - Research Agent"):

    Research Agent run            what was asked, and the result (status, topics, warnings, the process log's name)
      Read blog sources           articles per source, failed sources
      Choose articles             how many were too old, undated, used before; the articles the model gets
      Write topics                the topics, with each model call inside it (instructions, input, raw answer,
                                  tokens, time), retries included
      Scope judge                 improved version: in scope / left out, with the judge's model call
      Web search                  when the blogs are short: the search call, the pages read (with their dates),
                                  and the web topics' own Write topics / Scope judge steps

What is sent: the model calls (the same text the process log shows) and the short step summaries chosen here. Never
the configuration (it holds the Azure key): every step's inputs are listed by hand.

A LangSmith problem (no network, expired key) never stops a run: it is logged and the run goes on untraced. Traces
are sent in the background; the CLI waits for them before it exits (flush).
"""
from __future__ import annotations

import contextlib
import contextvars
import logging
import os
import sys
from typing import Any, Iterator

logger = logging.getLogger(__name__)

DEFAULT_PROJECT = "Marketing Agent - Research Agent"

# True while a research run is being traced: steps outside one (a test calling a function directly) send nothing.
_in_run: contextvars.ContextVar[bool] = contextvars.ContextVar("research_ls_run", default=False)


def _langsmith():
    """The langsmith package, or None when it isn't installed."""
    try:
        import langsmith
    except ImportError:
        return None
    return langsmith


def enabled() -> bool:
    """Tracing is on: LANGSMITH_TRACING is true, a key is set and the package is installed (read on every run)."""
    on = os.getenv("LANGSMITH_TRACING", "").strip().lower() in ("1", "true", "yes", "on")
    return on and bool(os.getenv("LANGSMITH_API_KEY", "").strip()) and _langsmith() is not None


def project() -> str:
    return os.getenv("LANGSMITH_PROJECT", "").strip() or DEFAULT_PROJECT


def wrap(client):
    """The OpenAI client with every model call recorded in the current step (only when tracing is on)."""
    if not enabled():
        return client
    try:
        from langsmith.wrappers import wrap_openai

        return wrap_openai(client)
    except Exception as exc:  # noqa: BLE001 - tracing must never stop a run
        logger.warning("LangSmith: could not wrap the model client (%s); model calls are not traced.", exc)
        return client


class _Span:
    """A step being traced; `end(...)` records what it produced. The no-op version is used when tracing is off."""

    def __init__(self, run_tree=None):
        self._rt = run_tree

    @property
    def trace_id(self) -> str | None:
        return str(getattr(self._rt, "trace_id", "") or "") or None

    def end(self, **outputs: Any) -> None:
        if self._rt is None:
            return
        try:
            self._rt.end(outputs=outputs)
        except Exception as exc:  # noqa: BLE001
            logger.warning("LangSmith: could not record a step's result (%s).", exc)


@contextlib.contextmanager
def _span(name: str, run_type: str, inputs: dict, **trace_kwargs) -> Iterator[_Span]:
    """One LangSmith span around a block. An error in the block is recorded on the span and raised again as usual;
    an error from LangSmith itself is only logged."""
    ls = _langsmith()
    try:
        cm = ls.trace(name, run_type, inputs=inputs, **trace_kwargs)
        run_tree = cm.__enter__()
    except Exception as exc:  # noqa: BLE001
        logger.warning("LangSmith: could not start the %r step (%s); it is not traced.", name, exc)
        yield _Span()
        return
    exc_info: tuple = (None, None, None)
    try:
        yield _Span(run_tree)
    except BaseException:
        exc_info = sys.exc_info()
        raise
    finally:
        try:
            cm.__exit__(*exc_info)
        except Exception as exc:  # noqa: BLE001
            logger.warning("LangSmith: could not close the %r step (%s).", name, exc)


@contextlib.contextmanager
def run(name: str, inputs: dict, metadata: dict, tags: list[str]) -> Iterator[_Span]:
    """The whole research run: one trace. Does nothing when tracing is off."""
    if not enabled():
        yield _Span()
        return
    ls = _langsmith()
    token = _in_run.set(True)
    try:
        try:
            context = ls.tracing_context(enabled=True, project_name=project())
            context.__enter__()
        except Exception as exc:  # noqa: BLE001
            logger.warning("LangSmith: tracing could not start (%s); this run is not traced.", exc)
            _in_run.set(False)
            yield _Span()
            return
        exc_info: tuple = (None, None, None)
        try:
            with _span(name, "chain", inputs, metadata=metadata, tags=tags) as span:
                yield span
        except BaseException:
            exc_info = sys.exc_info()
            raise
        finally:
            try:
                context.__exit__(*exc_info)
            except Exception as exc:  # noqa: BLE001
                logger.warning("LangSmith: could not close the tracing context (%s).", exc)
    finally:
        _in_run.reset(token)


@contextlib.contextmanager
def step(name: str, run_type: str = "chain", **inputs: Any) -> Iterator[_Span]:
    """One step inside a traced research run (model calls made inside it are nested under it). Does nothing outside
    a traced run."""
    if not _in_run.get():
        yield _Span()
        return
    with _span(name, run_type, inputs) as span:
        yield span


def flush(timeout: float = 30) -> None:
    """Waits until the traces are sent (for a process that is about to exit, such as the CLI)."""
    if not enabled():
        return
    try:
        from langsmith.run_trees import get_cached_client

        get_cached_client().flush(timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        logger.warning("LangSmith: could not send the last traces (%s).", exc)
