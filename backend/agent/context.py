"""Builds what the model reads at each step of a run (ported from Docupilot's fd_agent/agent/context.py).

The database is the record of a chat; this builds the model's input from it:
- the instructions (+ the summary of the earlier part of a long chat) as the system prompt;
- the chat from its first message to the newest, along parent_id;
- the notebook snapshot frozen on the message that started each run (so every request extends the previous one and
  the prompt cache keeps working), with the chat's settings and the files sent in it so far;
- the files sent with a message, after it: their list, and their text when it is short (agent/files.py);
- a stand-in result for any tool call that never got one (a run cut off by a restart);
- old tool results shortened (older than the last 2 messages from the person, over 1,200 characters);
- when the chat reaches 60% of the model's window, the older part replaced by a summary (the last 4 messages from the
  person always stay word for word).

The database may be slow (a remote Postgres), so a run reads the chat once (load_state) and then keeps its copy in
step with what it writes itself (ChatState.append), instead of reading the whole chat again at every step. No session
is held open while a model is thinking.
"""
from __future__ import annotations

import copy
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from agent import files as chat_files
from agent import prompts, store
from agent.config import AgentConfig, load_config
from agent.llm.base import LLMProvider, estimate_messages_tokens, estimate_tokens
from agent.llm.types import ChatMessage, LLMResponse
from agent.notebook import live_notes, notebook_block
from app.content_rules import settings_block
from app.db.models import AgentConversation, AgentFile, AgentMessage

log = logging.getLogger(__name__)

OLD_RESULT_CHAR_LIMIT = 1_200
# The post tools whose calls carry the person's way of saving changes in a chat (save_as; agent/tools/posts.py).
EDIT_TOOLS = ("edit_post", "set_hashtags")
# After these, in the same reply, the Assistant's changes are its own fixes (check_post's findings, a new post's).
FIX_AFTER = ("check_post", "generate_post")
KEEP_FULL_RESULTS_TURNS = 2
INTERRUPTED = "Not run: the reply was cut off before this tool ran."


@dataclass
class PathMessage:
    """A plain copy of an agent_messages row (database objects expire when their session closes)."""

    id: int
    parent_id: int | None
    role: str
    content: list[dict[str, Any]]
    status: str = "complete"
    provider: str | None = None
    model: str | None = None
    provider_raw: list | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def of(cls, m: AgentMessage) -> "PathMessage":
        return cls(
            id=m.id, parent_id=m.parent_id, role=m.role, content=copy.deepcopy(m.content or []), status=m.status,
            provider=m.provider, model=m.model, provider_raw=m.provider_raw, meta=dict(m.meta or {}),
        )


@dataclass
class ChatState:
    conversation_id: int
    public_id: str  # the chat's id as the page knows it
    summary: str | None
    summary_upto_id: int | None
    path: list[PathMessage]

    def append(self, m: PathMessage) -> None:
        self.path.append(m)


@dataclass
class BuiltContext:
    system: str
    messages: list[ChatMessage]
    estimated_tokens: int
    compacted: bool = False


# ---------------------------------------------------------------------------
# reading the chat


def load_path(session, conversation_id: int, leaf_id: int | None) -> list[PathMessage]:
    """The chat's messages from the first to `leaf_id`, along parent links."""
    if not leaf_id:
        return []
    rows = session.query(AgentMessage).filter(AgentMessage.conversation_id == conversation_id).all()
    by_id = {m.id: m for m in rows}
    path: list[PathMessage] = []
    cur = by_id.get(leaf_id)
    seen: set[int] = set()
    while cur is not None and cur.id not in seen:
        seen.add(cur.id)
        path.append(PathMessage.of(cur))
        cur = by_id.get(cur.parent_id) if cur.parent_id else None
    path.reverse()
    return path


def load_state(session, conversation: AgentConversation, leaf_id: int | None = None) -> ChatState:
    leaf = leaf_id if leaf_id is not None else conversation.current_leaf_id
    return ChatState(
        conversation_id=conversation.id,
        public_id=conversation.public_id,
        summary=conversation.summary,
        summary_upto_id=conversation.summary_upto_id,
        path=load_path(session, conversation.id, leaf),
    )


def _person_spoke(m: PathMessage) -> bool:
    """A message, an answer to the Assistant's questions (or a reply typed instead), or a reply typed instead of Go
    ahead."""
    meta = m.meta or {}
    return m.role == "user" or "answers" in meta or (meta.get("confirm") or {}).get("decision") == "declined"


def edit_choice(path: list[PathMessage]) -> str | None:
    """How the person wants changes to posts saved in this chat: "current" (in the version itself), "new" (as a new
    version), or None before they chose. The latest edit_post or set_hashtags call made for something they said gives
    it: the answer to the Assistant's question, or what they said for a later change. Not the Assistant's own fixes:
    its changes after a check_post or a new post in the same reply (the model can't be trusted to mark those itself),
    nor a new version made because the version couldn't be changed itself (save_as "new" with remember false)."""
    choice: str | None = None
    fixing = False
    for m in path:
        if _person_spoke(m):
            fixing = False
        if m.role != "assistant":
            continue
        for b in m.content or []:
            if b.get("type") != "tool_use":
                continue
            if b.get("name") in FIX_AFTER:
                fixing = True
            elif b.get("name") in EDIT_TOOLS and not fixing:
                args = b.get("input") or {}
                save_as = args.get("save_as")
                if save_as in ("current", "new") and not (save_as == "new" and args.get("remember") is False):
                    choice = save_as
    return choice


def edit_choice_block(choice: str | None) -> str:
    head = "# Changing posts in this chat\n"
    if choice == "current":
        return head + (
            'The person chose to have changes made in the version itself (save_as "current"). Do that without asking, '
            "unless they say otherwise for a change."
        )
    if choice == "new":
        return head + (
            'The person chose to have changes saved as a new version (save_as "new"). Do that without asking, unless '
            "they say otherwise for a change. It is for the changes they ask for: your own fixes after making, "
            'changing or checking a version go into that version itself (save_as "current").'
        )
    return head + (
        "Not chosen yet. Before you make the first change the person asks for, ask them once with ask_user whether to "
        "change the version itself or save the change as a new version, unless their message already says. Your own "
        "fixes after making or changing a version don't need this: they go into that version itself."
    )


def sent_files(session, conversation_id: int) -> list[AgentFile]:
    """The files sent in a chat so far, the oldest first (files still waiting in the message box are not)."""
    return (
        session.query(AgentFile)
        .filter(AgentFile.conversation_id == conversation_id, AgentFile.message_id.isnot(None))
        .order_by(AgentFile.id)
        .all()
    )


def snapshot_state(
    session, message: AgentMessage, user_name: str, user_role: str, path: list[PathMessage] | None = None
) -> str:
    """Freeze the notebook, this chat's settings and files, the person and today's date onto the message that starts
    a run.

    It is shown after that message from then on, so each model request is an exact extension of the one before
    (prompt caches only match whole earlier prompts). Within a run, tool results report what changed. `path` is the
    chat up to that message, for its settings."""
    state = prompts.build_state_block(
        notebook_block=notebook_block(live_notes(session)) + "\n" + settings_block(session), user_name=user_name,
        user_role=user_role,
        chat_block=edit_choice_block(edit_choice(path or [])),
        files_block=chat_files.state_block(sent_files(session, message.conversation_id)),
    )
    message.meta = {**(message.meta or {}), "context_state": state}
    return state


# ---------------------------------------------------------------------------
# turning the chat into model messages


def _state_blocks(m: PathMessage) -> list[dict[str, Any]]:
    state = (m.meta or {}).get("context_state")
    return [{"type": "text", "text": state}] if state else []


def _user_blocks(m: PathMessage) -> list[dict[str, Any]]:
    blocks = [copy.deepcopy(b) for b in m.content if b.get("type") == "text" and b.get("text")]
    files = (m.meta or {}).get("files_block")  # the files sent with the message, frozen when it was sent
    if files:
        blocks.append({"type": "text", "text": files})
    return blocks or [{"type": "text", "text": "(empty message)"}]


def _tool_blocks(m: PathMessage) -> list[dict[str, Any]]:
    out = []
    for b in m.content:
        if b.get("type") != "tool_result":
            continue
        b = copy.deepcopy(b)
        b.pop("pending", None)
        out.append(b)
    return out


def path_to_chat(path: list[PathMessage]) -> list[ChatMessage]:
    out: list[ChatMessage] = []
    for m in path:
        if m.role == "user":
            out.append(ChatMessage(role="user", content=_user_blocks(m) + _state_blocks(m)))
        elif m.role == "assistant":
            out.append(
                ChatMessage(
                    role="assistant",
                    content=copy.deepcopy(m.content) or [{"type": "text", "text": "(no output)"}],
                    provider_raw=m.provider_raw,
                    provider=m.provider or "",
                    model=m.model or "",
                )
            )
        elif m.role == "tool":
            out.append(ChatMessage(role="user", content=_tool_blocks(m) + _state_blocks(m)))
    return _sanitize(out)


def _sanitize(msgs: list[ChatMessage]) -> list[ChatMessage]:
    """Every tool call must have a result right after it (a run cut off by a restart or Stop may have none)."""
    out: list[ChatMessage] = []
    for i, m in enumerate(msgs):
        out.append(m)
        if m.role != "assistant":
            continue
        uses = [b for b in m.content if b.get("type") == "tool_use"]
        if not uses:
            continue
        nxt = msgs[i + 1] if i + 1 < len(msgs) else None
        has_results = nxt is not None and nxt.role == "user" and any(b.get("type") == "tool_result" for b in nxt.content)
        have = {b.get("tool_use_id") for b in nxt.content if b.get("type") == "tool_result"} if has_results else set()
        missing = [u for u in uses if u["id"] not in have]
        if not missing:
            continue
        stand_in = [
            {"type": "tool_result", "tool_use_id": u["id"], "is_error": True, "content": [{"type": "text", "text": INTERRUPTED}]}
            for u in missing
        ]
        if has_results:
            results = [b for b in nxt.content if b.get("type") == "tool_result"]
            nxt.content = results + stand_in + [b for b in nxt.content if b.get("type") != "tool_result"]
        else:
            out.append(ChatMessage(role="user", content=stand_in))
    return out


def _clear_old_results(msgs: list[ChatMessage]) -> None:
    """Shorten tool results older than the last KEEP_FULL_RESULTS_TURNS messages from the person."""
    human = [i for i, m in enumerate(msgs) if m.role == "user" and not any(b.get("type") == "tool_result" for b in m.content)]
    if len(human) <= KEEP_FULL_RESULTS_TURNS:
        return
    cutoff = human[-KEEP_FULL_RESULTS_TURNS]
    for m in msgs[:cutoff]:
        if m.role != "user":
            continue
        for b in m.content:
            if b.get("type") != "tool_result":
                continue
            inner = []
            for c in b.get("content", []):
                text = c.get("text", "") if c.get("type") == "text" else ""
                if len(text) > OLD_RESULT_CHAR_LIMIT:
                    c = {"type": "text", "text": text[:OLD_RESULT_CHAR_LIMIT] + "\n[... older tool result shortened; run the tool again if you need it]"}
                inner.append(c)
            b["content"] = inner


# ---------------------------------------------------------------------------
# summarizing a long chat


def _transcript_for_summary(path: list[PathMessage]) -> str:
    lines = []
    for m in path:
        if m.role == "user":
            sent = [f"{f.get('name')} (file {f.get('id')})" for f in (m.meta or {}).get("files") or []]
            lines.append(
                "PERSON: " + " ".join(b.get("text", "") for b in m.content if b.get("type") == "text")
                + (f" [sent the files {', '.join(sent)}]" if sent else "")
            )
        elif m.role == "assistant":
            for b in m.content:
                if b.get("type") == "text" and b.get("text"):
                    lines.append(f"ASSISTANT: {b['text']}")
                elif b.get("type") == "tool_use":
                    lines.append(f"ASSISTANT CALLED {b['name']}({str(b.get('input', {}))[:300]})")
        elif m.role == "tool":
            for b in m.content:
                if b.get("type") == "tool_result":
                    text = " ".join(c.get("text", "") for c in b.get("content", []) if c.get("type") == "text")
                    lines.append(f"RESULT: {text[:400]}")
    return "\n".join(lines)


@dataclass
class Compaction:
    response: LLMResponse
    latency_ms: int


def maybe_compact(provider: LLMProvider, state: ChatState, estimated: int, cfg: AgentConfig) -> Compaction | None:
    """Summarize the older part of the chat when the input reaches the trigger share of the window. Updates `state` and
    the conversation row; returns the summary call (for the trace), or None when nothing was done."""
    if estimated < int(provider.context_window * cfg.compaction_trigger_ratio):
        return None
    path = state.path
    ids = [m.id for m in path]
    start = ids.index(state.summary_upto_id) + 1 if state.summary_upto_id in ids else 0
    human = [i for i, m in enumerate(path) if m.role == "user" and i >= start]
    if len(human) <= cfg.compaction_keep_turns:
        return None
    cut = human[-cfg.compaction_keep_turns]
    chunk = path[start:cut]
    if not chunk:
        return None
    prior = f"Earlier summary:\n{state.summary}\n\n" if state.summary and start > 0 else ""
    t0 = time.monotonic()
    resp = provider.complete(
        system=prompts.compaction_prompt(),
        messages=[ChatMessage(role="user", content=[{"type": "text", "text": prior + "Transcript:\n" + _transcript_for_summary(chunk)}])],
        max_tokens=12_000,
        small=True,
    )
    latency_ms = int((time.monotonic() - t0) * 1000)
    summary = resp.text.strip()
    if not summary:
        return None
    state.summary = summary
    state.summary_upto_id = path[cut - 1].id
    with store.get_session() as s:
        conv = s.get(AgentConversation, state.conversation_id)
        if conv is not None:
            conv.summary = state.summary
            conv.summary_upto_id = state.summary_upto_id
    return Compaction(resp, latency_ms)


# ---------------------------------------------------------------------------
# main entry


def _assemble(state: ChatState) -> tuple[str, list[ChatMessage]]:
    summary_block = ""
    visible = state.path
    if state.summary and state.summary_upto_id:
        ids = [m.id for m in state.path]
        if state.summary_upto_id in ids:
            visible = state.path[ids.index(state.summary_upto_id) + 1 :]
            summary_block = "# Summary of the earlier part of this chat\n" + state.summary
    system = prompts.build_system_prompt(summary_block)
    msgs = path_to_chat(visible)
    while msgs and msgs[0].role != "user":  # the model input must start with the person
        msgs.pop(0)
    _clear_old_results(msgs)
    return system, msgs


def build_context(
    provider: LLMProvider, state: ChatState, cfg: AgentConfig | None = None, allow_compaction: bool = True
) -> tuple[BuiltContext, Compaction | None]:
    cfg = cfg or load_config()
    system, msgs = _assemble(state)
    estimated = estimate_tokens(system) + estimate_messages_tokens(msgs)
    compaction = maybe_compact(provider, state, estimated, cfg) if allow_compaction else None
    if compaction is not None:
        system, msgs = _assemble(state)
        estimated = estimate_tokens(system) + estimate_messages_tokens(msgs)
    return BuiltContext(system, msgs, estimated, compacted=compaction is not None), compaction
