"""The agent loop: model call -> tool calls -> results -> model call ... until the model answers without a tool
(ported from Docupilot's fd_agent/agent/loop.py, made synchronous: it runs in a background thread, agent/runs.py).

Each model call is saved as an assistant message and each batch of tool results as a tool message, so a run's work
survives even if its live view is lost. ask_user pauses the run: the tool message stays pending until the person
answers (agent/turns.py), and a new run continues from it. A tool that needs the person's go-ahead (making a post,
submitting it) pauses the run the same way with a "Go ahead?" card; once they agree, the next run starts by running
that tool, then carries on.

Database sessions are short and never held open while the model is thinking (the database may be a remote Postgres
where each request takes a moment).
"""
from __future__ import annotations

import dataclasses
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from agent import prompts, store
from agent.acting import acting
from agent.config import load_config
from agent.context import ChatState, PathMessage, build_context, load_state, snapshot_state
from agent.llm import get_provider
from agent.llm.types import ChatMessage, LLMError, Usage
from agent.outcome import ToolOutcome
from agent.runs import RunHandle
from agent.tools import (
    ConfirmPreview,
    ToolContext,
    confirm_preview,
    describe_call,
    execute_tool,
    needs_confirmation,
    tool_specs,
    validate_tool_input,
)
from agent.tools.direct import CHECKS_NOW, asks_for_action_now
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
STOPPED_TOOL = "Not run: the person stopped the reply."
QUESTIONS_FIRST = "Not run: ask your questions first, then propose this action with their answers in hand."
ONE_ACTION = (
    "Not run: only one action that needs the person's go-ahead can wait at a time. Propose this one again after the "
    "first is settled."
)
WAITING_FOR_GO_AHEAD = "(waiting for the person to press Go ahead or Not now)"


@dataclass
class Person:
    """Who the run works for: the owner of the chat. The Assistant acts with their rights."""

    id: int
    name: str
    role: str
    email: str = ""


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


def _add_run_usage(session, run_id: int, usage: Usage, step: bool) -> None:
    values: dict[Any, Any] = {
        AgentRun.input_tokens: AgentRun.input_tokens + usage.input_tokens,
        AgentRun.output_tokens: AgentRun.output_tokens + usage.output_tokens,
        AgentRun.cached_tokens: AgentRun.cached_tokens + usage.cached_tokens,
    }
    if step:
        values[AgentRun.steps] = AgentRun.steps + 1
    session.query(AgentRun).filter(AgentRun.id == run_id).update(values, synchronize_session=False)


def _save_message(
    state: ChatState, tracer: Tracer, *, run_usage: Usage | None = None, extra_usage: Usage | None = None,
    **fields: Any,
) -> PathMessage:
    """Save a message as the chat's newest (plus pending trace events and the run's token counts: `run_usage` is a
    model step's, `extra_usage` what the tools' pipeline calls used); returns its copy, added to the run's view."""
    with store.get_session() as s:
        msg = AgentMessage(conversation_id=state.conversation_id, **fields)
        s.add(msg)
        s.flush()
        _set_leaf(s, state.conversation_id, msg.id)
        if run_usage is not None:
            _add_run_usage(s, tracer.run_id, run_usage, step=True)
        if extra_usage is not None and extra_usage.input_tokens + extra_usage.output_tokens:
            _add_run_usage(s, tracer.run_id, extra_usage, step=False)
        tracer.flush(s)
        saved = PathMessage.of(msg)
    state.append(saved)
    return saved


def _update_message(
    state: ChatState, tracer: Tracer, message_id: int, *, content: list[dict[str, Any]], status: str,
    meta: dict[str, Any], extra_usage: Usage | None = None,
) -> PathMessage:
    """Rewrite a saved message (the tool message of an action the person allowed, once it has run)."""
    with store.get_session() as s:
        s.query(AgentMessage).filter(AgentMessage.id == message_id).update(
            {AgentMessage.content: content, AgentMessage.status: status, AgentMessage.meta: meta},
            synchronize_session=False,
        )
        if extra_usage is not None and extra_usage.input_tokens + extra_usage.output_tokens:
            _add_run_usage(s, tracer.run_id, extra_usage, step=False)
        tracer.flush(s)
        saved = PathMessage.of(s.get(AgentMessage, message_id))
    state.path = [saved if m.id == message_id else m for m in state.path]
    return saved


@dataclass
class ToolRun:
    """One tool call done: its result for the model, its activity row, its cards and what its pipeline calls used."""

    block: dict[str, Any]
    activity: dict[str, Any]
    cards: list[dict[str, Any]]
    usage: Usage


def _run_tool(
    ctx: ToolContext, handle: RunHandle, tracer: Tracer, key: str, message_id: int, tu: dict[str, Any],
    forced: ToolOutcome | None = None,
) -> ToolRun:
    """Run one tool call as the Assistant (agent/acting.py), or report `forced` instead of running it."""
    label = describe_call(tu)
    # The post (and version) or topic it works on, so the page's work panel can show it while the tool runs.
    refs = {
        k: v for k, v in (tu.get("input") or {}).items()
        if k in ("post_id", "version_number", "topic_id") and type(v) is int
    }
    handle.emit(
        "tool_call", key=key, message_id=message_id, tool_use_id=tu["id"], name=tu["name"], label=label, **refs
    )
    t1 = time.monotonic()
    calls: list[dict[str, Any]] = []
    walked: list[dict[str, str]] = []  # the steps it went through, for its row in the chat
    if forced is not None:
        outcome = forced
    else:
        # The tool knows which call it is, so what it shows while it runs (an edit's words) lands on its row.
        call = dataclasses.replace(ctx, tool_use_id=tu["id"], step_key=key, steps=walked)
        with acting(call) as calls:
            outcome = execute_tool(call, tu)
    tracer.add(
        "tool_call", name=tu["name"],
        data={
            "tool_use_id": tu["id"], "input": _trim(tu.get("input")), "is_error": outcome.is_error,
            "output": _trim(outcome.content, 2_000), "label": label,
        },
        latency_ms=int((time.monotonic() - t1) * 1000),
    )
    used = Usage()
    for c in calls:
        used.add(Usage(c["input_tokens"], c["output_tokens"], c["cached_tokens"]))
        tracer.add(
            "tool_llm", name=c["model"],
            data={"tool": tu["name"], "tool_use_id": tu["id"], "purpose": c["purpose"], "cached_tokens": c["cached_tokens"]},
            input_tokens=c["input_tokens"], output_tokens=c["output_tokens"],
        )
    cards = [dict(card) for card in outcome.cards]
    for card in cards:
        handle.emit("card", key=key, tool_use_id=tu["id"], card=card)
    summary = outcome.summary or label
    handle.emit(
        "tool_result", key=key, message_id=message_id, tool_use_id=tu["id"], name=tu["name"],
        ok=not outcome.is_error, summary=summary,
    )
    return ToolRun(
        block={"type": "tool_result", "tool_use_id": tu["id"], "content": outcome.content, "is_error": outcome.is_error},
        activity={"name": tu["name"], "label": label, "summary": summary, "ok": not outcome.is_error,
                  **({"steps": walked} if walked else {})},
        cards=cards,
        usage=used,
    )


def _approved_action(leaf: PathMessage | None) -> dict[str, Any] | None:
    """The action waiting at the end of the chat that the person has just allowed, if any."""
    if leaf is None or leaf.role != "tool" or leaf.status != "pending":
        return None
    confirm = (leaf.meta or {}).get("confirm") or {}
    return confirm if confirm.get("decision") == "approved" and not confirm.get("ran") else None


def _run_approved_action(
    ctx: ToolContext, handle: RunHandle, tracer: Tracer, state: ChatState, leaf: PathMessage, confirm: dict[str, Any],
    totals: Usage,
) -> None:
    """Run the action the person allowed and put its result where the card's placeholder was."""
    key = f"r{handle.id}a"
    tu = {"id": confirm["tool_use_id"], "name": confirm["name"], "input": confirm.get("input") or {}}
    handle.emit("message_started", key=key, parent_id=leaf.id)
    handle.emit("tool_started", key=key, tool_use_id=tu["id"], name=tu["name"], label=describe_call(tu))
    done = _run_tool(ctx, handle, tracer, key, leaf.id, tu, ToolOutcome.error(STOPPED_TOOL) if handle.cancelled else None)
    totals.add(done.usage)
    content = [
        done.block if b.get("type") == "tool_result" and b.get("tool_use_id") == tu["id"] else b
        for b in leaf.content or []
    ]
    meta = dict(leaf.meta or {})
    meta["tools"] = {**(meta.get("tools") or {}), tu["id"]: done.activity}
    if done.cards:
        meta["cards"] = [*(meta.get("cards") or []), *done.cards]
    meta["confirm"] = {**confirm, "ran": True}
    _update_message(state, tracer, leaf.id, content=content, status="complete", meta=meta, extra_usage=done.usage)


def message_dict(m: AgentMessage | PathMessage, created_at: datetime | None = None) -> dict[str, Any]:
    """A message as the Assistant page reads it (without the model's raw output, the notebook snapshot or the text of
    its files: meta.files lists them)."""
    meta = {k: v for k, v in (m.meta or {}).items() if k not in ("context_state", "files_block")}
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


def _latest_words(m: PathMessage | None) -> str:
    """What the person wrote to start this run: their message, or what they typed instead of answering a card."""
    if m is None:
        return ""
    if m.role == "user":
        return "".join(b.get("text", "") for b in m.content if b.get("type") == "text")
    confirm = (m.meta or {}).get("confirm") or {}
    if confirm:
        return (confirm.get("note") or "") if confirm.get("decision") == "declined" else ""
    return (m.meta or {}).get("answer_note") or ""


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
        state = load_state(s, conv)
        if trigger is not None:
            snapshot_state(s, trigger, person.name, person.role, state.path)
            s.flush()
            for m in state.path:  # the copy read before the snapshot was added
                if m.id == trigger.id:
                    m.meta = dict(trigger.meta or {})
        needs_title = (conv.title or "") in ("", NEW_CHAT_TITLE)
        s.query(AgentRun).filter(AgentRun.id == handle.id).update(
            {AgentRun.model: provider.model or ""}, synchronize_session=False
        )
    handle.emit("run_started", run_id=handle.id, conversation_id=state.public_id, trigger_message_id=trigger_message_id)

    ctx = ToolContext(
        conversation_id=conversation_id, user_id=person.id, user_name=person.name, user_role=person.role,
        run=handle, run_id=handle.id, user_email=person.email,
    )
    tools = tool_specs()
    totals = Usage()
    steps = 0
    status = "done"
    error_text = ""
    try:
        allowed = _approved_action(state.path[-1] if state.path else None)
        if allowed is not None:
            _run_approved_action(ctx, handle, tracer, state, state.path[-1], allowed, totals)
        # "Publish post 80" is checked every time: the model may not say no from what it read earlier in the chat.
        look_first = asks_for_action_now(_latest_words(state.path[-1] if state.path else None))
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
            events = provider.stream(
                system=built.system, messages=built.messages, tools=tools,
                must_use=CHECKS_NOW if look_first and step == 0 else (),
            )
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
            cards: list[dict[str, Any]] = []
            step_usage = Usage()
            cut_off = response.stop_reason == "max_tokens"
            asks = not cut_off and any(
                tu["name"] == "ask_user" and not validate_tool_input("ask_user", tu.get("input") or {})
                for tu in tool_uses
            )
            pending_ask: dict[str, Any] | None = None
            pending_action: tuple[dict[str, Any], ConfirmPreview] | None = None
            for tu in tool_uses:
                if tu["name"] == "ask_user" and pending_ask is None and asks \
                        and not validate_tool_input("ask_user", tu.get("input") or {}):
                    pending_ask = tu
                    continue
                forced: ToolOutcome | None = None
                if cut_off:
                    forced = ToolOutcome.error(CUT_OFF_TOOL)
                elif handle.cancelled:
                    forced = ToolOutcome.error(STOPPED_TOOL)
                elif needs_confirmation(tu["name"]):
                    if asks:
                        forced = ToolOutcome.error(QUESTIONS_FIRST)
                    elif pending_action is not None:
                        forced = ToolOutcome.error(ONE_ACTION)
                    else:
                        preview = confirm_preview(ctx, tu)
                        if isinstance(preview, ToolOutcome):
                            forced = preview  # bad input, unknown post...: the model reads it at once
                        elif preview is not None:  # None: the person asked for exactly this, so it runs now
                            pending_action = (tu, preview)
                            continue
                done = _run_tool(ctx, handle, tracer, key, msg_id, tu, forced)
                results.append(done.block)
                activity[tu["id"]] = done.activity
                cards += done.cards
                step_usage.add(done.usage)
            totals.add(step_usage)

            meta: dict[str, Any] = {"run_id": handle.id, "tools": activity}
            if cards:
                meta["cards"] = cards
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
            confirm: dict[str, Any] | None = None
            if pending_action is not None:
                tu, preview = pending_action
                results.append(
                    {
                        "type": "tool_result", "tool_use_id": tu["id"], "pending": True,
                        "content": [{"type": "text", "text": WAITING_FOR_GO_AHEAD}],
                    }
                )
                confirm = {
                    "tool_use_id": tu["id"], "name": tu["name"], "input": tu.get("input") or {},
                    "label": describe_call(tu), "title": preview.title, "lines": list(preview.lines),
                    "warnings": list(preview.warnings), "decision": None,
                }
                meta["confirm"] = confirm
            waiting = pending_ask is not None or confirm is not None
            tool_msg = _save_message(
                state, tracer, extra_usage=step_usage, parent_id=msg_id, role="tool", content=results,
                status="pending" if waiting else "complete", meta=meta,
            )
            handle.emit("tool_message", message=message_dict(tool_msg, _now()))
            if pending_ask is not None:
                handle.emit("questions", message_id=tool_msg.id, tool_use_id=pending_ask["id"], questions=questions)
            if confirm is not None:
                handle.emit("confirm", message_id=tool_msg.id, tool_use_id=confirm["tool_use_id"], confirm=confirm)
            if waiting:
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
    handle.emit("title", conversation_id=state.public_id, title=title)


def fail_interrupted_runs() -> int:
    """At server start: runs still marked running were cut off by the restart (live runs live in this process).
    Marks them as errors. Returns how many."""
    with store.get_session() as s:
        return s.query(AgentRun).filter(AgentRun.status == "running").update(
            {AgentRun.status: "error", AgentRun.error: "Interrupted: the app restarted during this reply.", AgentRun.ended_at: _now()},
            synchronize_session=False,
        )
