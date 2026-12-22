"""The agent loop: model call -> tool calls -> results -> model call ... until the model answers without a tool
(ported from Docupilot's fd_agent/agent/loop.py, made synchronous: it runs in a background thread, agent/runs.py).

Each model call is saved as an assistant message and each batch of tool results as a tool message, so a run's work
survives even if its live view is lost. ask_user pauses the run: the tool message stays pending until the person
answers (agent/turns.py), and a new run continues from it.

Database sessions are short and never held open while the model is thinking (the database may be a remote Postgres
where each request takes a moment).
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from agent import prompts, store
from agent.config import load_config
from agent.context import ChatState, PathMessage, build_context, load_state, snapshot_state
from agent.llm import get_provider
from agent.llm.types import ChatMessage, LLMError, Usage
from agent.outcome import ToolOutcome
from agent.runs import RunHandle
from agent.tools import ToolContext, describe_call, execute_tool, tool_specs, validate_tool_input
from app.db.models import AgentConversation, AgentMessage, AgentRun, AgentTraceEvent

log = logging.getLogger(__name__)

NEW_CHAT_TITLE = "New chat"
STEP_LIMIT_NOTICE = "Paused after the most steps allowed for one reply. Say “continue” to keep going."
OUTPUT_LIMIT_NOTICE = "The reply reached the length limit. Say “continue” to get the rest."
SUMMARIZED_NOTICE = "Earlier parts of this chat were summarized so it fits what the model can read."
REFUSAL_MESSAGE = "The model would not continue with this request. Try asking it another way."
CUT_OFF_TOOL = (
    "Not run: your reply reached the length limit, so this call may be incomplete. Ask for less at a time."
)


@dataclass
class Person:
    """Who the run works for: the owner of the chat. The Assistant acts with their rights."""

    id: int
    name: str
    role: str


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _trim(value: Any, limit: int = 4_000) -> Any:
    """Keep traces readable: shorten long strings in tool inputs and outputs."""
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + f"... [{len(value) - limit} more characters]"
    if isinstance(value, list):
        return [_trim(v, limit) for v in value]
    if isinstance(value, dict):
        return {k: _trim(v, limit) for k, v in value.items()}
    return value


class Tracer:
    """Collects a run's trace events and writes them with the next database write (one fewer trip to the database)."""

    def __init__(self, run_id: int) -> None:
        self.run_id = run_id
        self.seq = 0
        self.pending: list[AgentTraceEvent] = []

    def add(self, type_: str, name: str = "", data: dict[str, Any] | None = None, **kw: Any) -> None:
        self.seq += 1
        self.pending.append(
            AgentTraceEvent(run_id=self.run_id, seq=self.seq, type=type_, name=(name or "")[:200], data=data or {}, **kw)
        )

    def flush(self, session) -> None:
        if self.pending:
            session.add_all(self.pending)
            self.pending = []


def _set_leaf(session, conversation_id: int, leaf_id: int) -> None:
    session.query(AgentConversation).filter(AgentConversation.id == conversation_id).update(
        {AgentConversation.current_leaf_id: leaf_id, AgentConversation.updated_at: _now()}, synchronize_session=False
    )


def _save_message(state: ChatState, tracer: Tracer, *, run_usage: Usage | None = None, **fields: Any) -> PathMessage:
    """Save a message as the chat's newest (plus pending trace events and the run's token counts); returns its copy,
    already added to the run's view of the chat."""
    with store.get_session() as s:
        msg = AgentMessage(conversation_id=state.conversation_id, **fields)
        s.add(msg)
        s.flush()
        _set_leaf(s, state.conversation_id, msg.id)
        if run_usage is not None:
            s.query(AgentRun).filter(AgentRun.id == tracer.run_id).update(
                {
                    AgentRun.steps: AgentRun.steps + 1,
                    AgentRun.input_tokens: AgentRun.input_tokens + run_usage.input_tokens,
                    AgentRun.output_tokens: AgentRun.output_tokens + run_usage.output_tokens,
                    AgentRun.cached_tokens: AgentRun.cached_tokens + run_usage.cached_tokens,
                },
                synchronize_session=False,
            )
        tracer.flush(s)
        saved = PathMessage.of(msg)
    state.append(saved)
    return saved


def message_dict(m: AgentMessage | PathMessage, created_at: datetime | None = None) -> dict[str, Any]:
    """A message as the Assistant page reads it (without the model's raw output or the notebook snapshot)."""
    meta = {k: v for k, v in (m.meta or {}).items() if k != "context_state"}
    when = getattr(m, "created_at", None) or created_at
    return {
        "id": m.id,
        "parent_id": m.parent_id,
        "role": m.role,
        "content": m.content or [],
        "status": m.status,
        "meta": meta,
        "created_at": when.isoformat() if when else None,
    }


def run_agent(handle: RunHandle, conversation_id: int, trigger_message_id: int | None, person: Person) -> None:
    provider = get_provider()
    cfg = load_config()
    tracer = Tracer(handle.id)
    with store.get_session() as s:
        conv = s.get(AgentConversation, conversation_id)
        if conv is None:
            handle.emit("error", message="This chat no longer exists.")
            handle.finish("error")
            return
        trigger = s.get(AgentMessage, trigger_message_id) if trigger_message_id else None
        if trigger is not None:
            snapshot_state(s, trigger, person.name, person.role)
            s.flush()
        state = load_state(s, conv)
        needs_title = (conv.title or "") in ("", NEW_CHAT_TITLE)
        s.query(AgentRun).filter(AgentRun.id == handle.id).update(
            {AgentRun.model: provider.model or ""}, synchronize_session=False
        )
    handle.emit("run_started", run_id=handle.id, conversation_id=conversation_id, trigger_message_id=trigger_message_id)

    ctx = ToolContext(
        conversation_id=conversation_id, user_id=person.id, user_name=person.name, user_role=person.role,
        run=handle, run_id=handle.id,
    )
    tools = tool_specs()
    totals = Usage()
    steps = 0
    status = "done"
    error_text = ""
    try:
        for step in range(cfg.max_steps):
            if handle.cancelled:
                status = "stopped"
                break
            built, compaction = build_context(provider, state, cfg)
            if compaction is not None:
                u = compaction.response.usage
                totals.add(u)
                tracer.add(
                    "compaction", name=compaction.response.model, data={"summary_chars": len(state.summary or "")},
                    input_tokens=u.input_tokens, output_tokens=u.output_tokens, latency_ms=compaction.latency_ms,
                )
                handle.emit("notice", message=SUMMARIZED_NOTICE)

            parent_id = state.path[-1].id if state.path else None
            key = f"r{handle.id}s{step}"  # names this step's live events until its message is saved
            handle.emit("message_started", key=key, parent_id=parent_id)
            t0 = time.monotonic()
            response = None
            partial: list[str] = []
            interrupted = False
            events = provider.stream(system=built.system, messages=built.messages, tools=tools)
            try:
                for ev in events:
                    if handle.cancelled:
                        interrupted = True
                        break
                    if ev.type == "text":
                        partial.append(ev.text)
                        handle.emit("text_delta", key=key, text=ev.text)
                    elif ev.type == "tool_start":
                        # The label before the input is known ("Looking up posts"); tool_call refines it.
                        start_label = describe_call({"name": ev.tool_name, "input": {}}).rstrip(" :")
                        handle.emit(
                            "tool_started", key=key, tool_use_id=ev.tool_id, name=ev.tool_name, label=start_label,
                        )
                    elif ev.type == "done":
                        response = ev.response
            finally:
                close = getattr(events, "close", None)
                if close is not None:
                    close()
            latency_ms = int((time.monotonic() - t0) * 1000)

            if interrupted or response is None:
                if partial:
                    saved = _save_message(
                        state, tracer, parent_id=parent_id, role="assistant",
                        content=[{"type": "text", "text": "".join(partial)}], provider=provider.name,
                        model=provider.model, status="stopped", meta={"run_id": handle.id},
                    )
                    handle.emit("message_completed", key=key, message_id=saved.id, status="stopped")
                status = "stopped"
                break

            steps += 1
            totals.add(response.usage)
            tracer.add(
                "llm_call", name=response.model,
                data={
                    "stop_reason": response.stop_reason, "estimated_prompt_tokens": built.estimated_tokens,
                    "messages": len(built.messages), "tool_calls": [t["name"] for t in response.tool_uses],
                    "cached_tokens": response.usage.cached_tokens, "text": _trim(response.text, 1_500),
                },
                input_tokens=response.usage.input_tokens, output_tokens=response.usage.output_tokens,
                latency_ms=latency_ms,
            )
            saved = _save_message(
                state, tracer, run_usage=response.usage, parent_id=parent_id, role="assistant",
                content=response.content or [{"type": "text", "text": ""}], provider=response.provider,
                model=response.model, provider_raw=response.raw, usage=response.usage.as_dict(),
                meta={"run_id": handle.id, "stop_reason": response.stop_reason},
            )
            msg_id = saved.id
            handle.emit("message_completed", key=key, message_id=msg_id, status="complete", usage=response.usage.as_dict())

            if response.stop_reason == "refusal":
                handle.emit("error", message=REFUSAL_MESSAGE)
                break
            tool_uses = response.tool_uses
            if not tool_uses:
                if response.stop_reason == "max_tokens":
                    handle.emit("notice", message=OUTPUT_LIMIT_NOTICE)
                break

            results: list[dict[str, Any]] = []
            activity: dict[str, dict[str, Any]] = {}
            pending_ask: dict[str, Any] | None = None
            for tu in tool_uses:
                if tu["name"] == "ask_user" and pending_ask is None and response.stop_reason != "max_tokens" \
                        and not validate_tool_input("ask_user", tu.get("input") or {}):
                    pending_ask = tu
                    continue
                label = describe_call(tu)
                handle.emit("tool_call", key=key, message_id=msg_id, tool_use_id=tu["id"], name=tu["name"], label=label)
                t1 = time.monotonic()
                if response.stop_reason == "max_tokens":
                    outcome = ToolOutcome.error(CUT_OFF_TOOL)
                else:
                    outcome = execute_tool(ctx, tu)
                results.append(
                    {"type": "tool_result", "tool_use_id": tu["id"], "content": outcome.content, "is_error": outcome.is_error}
                )
                tracer.add(
                    "tool_call", name=tu["name"],
                    data={
                        "tool_use_id": tu["id"], "input": _trim(tu.get("input")), "is_error": outcome.is_error,
                        "output": _trim(outcome.content, 2_000), "label": label,
                    },
                    latency_ms=int((time.monotonic() - t1) * 1000),
                )
                summary = outcome.summary or label
                activity[tu["id"]] = {"name": tu["name"], "label": label, "summary": summary, "ok": not outcome.is_error}
                handle.emit(
                    "tool_result", key=key, message_id=msg_id, tool_use_id=tu["id"], name=tu["name"],
                    ok=not outcome.is_error, summary=summary,
                )

            meta: dict[str, Any] = {"run_id": handle.id, "tools": activity}
            questions: list[dict[str, Any]] = []
            if pending_ask is not None:
                results.append(
                    {
                        "type": "tool_result", "tool_use_id": pending_ask["id"], "pending": True,
                        "content": [{"type": "text", "text": "(waiting for the person's answers)"}],
                    }
                )
                questions = [
                    {**q, "multi_select": bool(q.get("multi_select", False))} for q in pending_ask["input"]["questions"]
                ]
                meta.update(questions=questions, tool_use_id=pending_ask["id"])
            tool_msg = _save_message(
                state, tracer, parent_id=msg_id, role="tool", content=results,
                status="pending" if pending_ask is not None else "complete", meta=meta,
            )
            handle.emit("tool_message", message=message_dict(tool_msg, _now()))
            if pending_ask is not None:
                handle.emit("questions", message_id=tool_msg.id, tool_use_id=pending_ask["id"], questions=questions)
                status = "waiting_user"
                break
        else:
            handle.emit("notice", message=STEP_LIMIT_NOTICE)
    except LLMError as e:
        status = "error"
        error_text = str(e)
        tracer.add("error", data={"message": error_text})
        handle.emit("error", message=error_text)
    except Exception as e:  # noqa: BLE001 - the run must end cleanly whatever happened
        log.exception("Assistant run %s failed", handle.id)
        status = "error"
        error_text = f"{type(e).__name__}: {e}"
        tracer.add("error", data={"message": error_text})
        handle.emit("error", message=f"Something went wrong: {error_text}")
    finally:
        try:
            with store.get_session() as s:
                s.query(AgentRun).filter(AgentRun.id == handle.id).update(
                    {AgentRun.status: status, AgentRun.error: error_text[:4000] or None, AgentRun.ended_at: _now()},
                    synchronize_session=False,
                )
                tracer.flush(s)
        except Exception:  # noqa: BLE001 - e.g. the chat was deleted during the run
            log.exception("Could not save the end of Assistant run %s", handle.id)
        if needs_title and status in ("done", "waiting_user"):
            _maybe_title(provider, state, tracer, handle)
        handle.emit("run_completed", run_id=handle.id, status=status, usage={**totals.as_dict(), "steps": steps})
        handle.finish(status)


def _maybe_title(provider, state: ChatState, tracer: Tracer, handle: RunHandle) -> None:
    first = next((m for m in state.path if m.role == "user"), None)
    if first is None:
        return
    text = " ".join(b.get("text", "") for b in first.content if b.get("type") == "text").strip()
    title = " ".join(text.split())[:60] or NEW_CHAT_TITLE
    if provider.name != "fake" and provider.configured:
        try:
            t0 = time.monotonic()
            resp = provider.complete(
                system=prompts.title_prompt(),
                messages=[ChatMessage(role="user", content=[{"type": "text", "text": text[:1500]}])],
                max_tokens=1_000,  # a ceiling: reasoning models spend part of it thinking
                small=True,
            )
            tracer.add(
                "title", name=resp.model, data={"title": resp.text.strip()[:200]},
                input_tokens=resp.usage.input_tokens, output_tokens=resp.usage.output_tokens,
                latency_ms=int((time.monotonic() - t0) * 1000),
            )
            candidate = resp.text.strip().strip('"').strip()
            if candidate:
                title = candidate[:80]
        except LLMError:
            pass
    try:
        with store.get_session() as s:
            s.query(AgentConversation).filter(AgentConversation.id == state.conversation_id).update(
                {AgentConversation.title: title}, synchronize_session=False
            )
            tracer.flush(s)
    except Exception:  # noqa: BLE001 - a title is not worth failing the run for
        log.exception("Could not save the title of chat %s", state.conversation_id)
        return
    handle.emit("title", conversation_id=state.conversation_id, title=title)


def fail_interrupted_runs() -> int:
    """At server start: runs still marked running were cut off by the restart (live runs live in this process).
    Marks them as errors. Returns how many."""
    with store.get_session() as s:
        return s.query(AgentRun).filter(AgentRun.status == "running").update(
            {AgentRun.status: "error", AgentRun.error: "Interrupted: the app restarted during this reply.", AgentRun.ended_at: _now()},
            synchronize_session=False,
        )
