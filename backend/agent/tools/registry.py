"""The Assistant's tools: each one is a name, a description (instructions to the model on when to use it), an input
form (JSON schema) and the Python that runs it (ported from Docupilot's fd_agent/agent/tools.py).

The model only *asks* for a tool; this code checks the input against the form, runs it, and returns the result, or an
error the model can read and correct. A failing tool never ends the run.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from agent.llm.types import ToolSpec
from agent.outcome import ToolOutcome
from agent.runs import RunHandle

log = logging.getLogger(__name__)


@dataclass
class ToolContext:
    """Who the tool works for: the person whose chat this is (the Assistant acts with that person's rights)."""

    conversation_id: int
    user_id: int
    user_name: str
    user_role: str
    run: RunHandle | None = None
    run_id: int | None = None
    user_email: str = ""
    # Set while one tool call runs (agent/loop.py): the call's id and its step, for events about it (a live draft).
    tool_use_id: str | None = None
    step_key: str | None = None
    # check_post calls in this run, by (post id, version number): the Assistant's own rounds of fixes (agent/tools/posts.py).
    checks: dict[tuple[int, int], int] = field(default_factory=dict)

    # The steps the running tool call has gone through, [{text, note?}]: shown live, then kept with its row.
    steps: list[dict[str, str]] = field(default_factory=list)

    def emit(self, type_: str, **data: Any) -> None:
        if self.run is not None:
            self.run.emit(type_, **data)

    def step(self, name: str, text: str) -> None:
        """A step of the running call starts now."""
        self.steps.append({"text": text})
        self.emit("progress", key=self.step_key, tool_use_id=self.tool_use_id, step=name, text=text)

    def step_note(self, note: str) -> None:
        """What came out of the step that is running."""
        if self.steps:
            self.steps[-1]["note"] = note
            self.emit("progress_note", key=self.step_key, tool_use_id=self.tool_use_id, note=note)


@dataclass
class ConfirmPreview:
    """What the "Go ahead?" card says before a gated tool runs: a question, plain lines, and things to know."""

    title: str
    lines: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


Impl = Callable[[ToolContext, dict[str, Any]], ToolOutcome]
Label = Callable[[dict[str, Any]], str]
# None: the person asked for exactly this already, so it runs without a card.
Preview = Callable[[ToolContext, dict[str, Any]], "ConfirmPreview | ToolOutcome | None"]


@dataclass(frozen=True)
class Tool:
    spec: ToolSpec
    impl: Impl | None  # None: handled by the loop itself (ask_user)
    label: Label | None = None
    # Set for tools the person must allow first (making a post, submitting it): what the card says. The loop holds
    # the call until they press Go ahead (agent/loop.py).
    confirm: Preview | None = None


TOOLS: dict[str, Tool] = {}


def register(
    name: str, description: str, parameters: dict[str, Any], label: Label | None = None, confirm: Preview | None = None
):
    """Decorator: register the function as the tool `name` (`confirm`: ask the person before it runs)."""

    def wrap(fn: Impl | None) -> Impl | None:
        TOOLS[name] = Tool(ToolSpec(name, description, parameters), fn, label, confirm)
        return fn

    return wrap


def needs_confirmation(name: str) -> bool:
    _load()
    tool = TOOLS.get(name)
    return tool is not None and tool.confirm is not None


def confirm_preview(ctx: ToolContext, tool_use: dict[str, Any]) -> ConfirmPreview | ToolOutcome | None:
    """The card for a gated call, an answer the model reads at once (bad input, unknown post, nothing to do), or None
    to run it now without a card."""
    name = tool_use.get("name", "")
    args = tool_use.get("input") or {}
    problem = validate_tool_input(name, args)
    if problem:
        return ToolOutcome.error(problem)
    tool = TOOLS[name]
    try:
        return tool.confirm(ctx, args)  # type: ignore[misc]
    except Exception as e:  # a bug here must not end the run either
        log.exception("Assistant tool %s preview failed", name)
        return ToolOutcome.error(f"{name} failed: {type(e).__name__}: {e}")


def obj(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


STR = {"type": "string"}
STR_LIST = {"type": "array", "items": STR}


def tool_specs() -> list[ToolSpec]:
    _load()
    return [t.spec for t in TOOLS.values()]


def _load() -> None:
    # Importing the tool modules registers their tools.
    from agent.tools import ask, content_rules, files, notes, posts, read, research, reviews, videos  # noqa: F401


# ---------------------------------------------------------------------------
# input checks


def validate(schema: dict[str, Any], value: Any, path: str = "input") -> list[str]:
    errs: list[str] = []
    t = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int, "number": (int, float)}
    if t and t in types and (not isinstance(value, types[t]) or (t in ("integer", "number") and isinstance(value, bool))):
        return [f"{path} must be {t}"]
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path} must be one of {schema['enum']}")
    if t == "object":
        for r in schema.get("required", []):
            if r not in value:
                errs.append(f"{path}.{r} is required")
        for k, sub in (schema.get("properties") or {}).items():
            if k in value and value[k] is not None:
                errs.extend(validate(sub, value[k], f"{path}.{k}"))
    if t == "array":
        if "minItems" in schema and len(value) < schema["minItems"]:
            errs.append(f"{path} needs at least {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errs.append(f"{path} allows at most {schema['maxItems']} items")
        if "items" in schema:
            for i, item in enumerate(value):
                errs.extend(validate(schema["items"], item, f"{path}[{i}]"))
    if t in ("integer", "number"):
        if "minimum" in schema and value < schema["minimum"]:
            errs.append(f"{path} must be at least {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errs.append(f"{path} must be at most {schema['maximum']}")
    return errs


def validate_tool_input(name: str, args: dict[str, Any]) -> str | None:
    """None when the input fits the tool's form, else what is wrong (sent back to the model)."""
    _load()
    if "__invalid_json__" in args:
        return "Your tool input was not valid JSON (possibly cut off). Send it again, shorter."
    tool = TOOLS.get(name)
    if tool is None:
        return f"Unknown tool '{name}'. Available tools: {', '.join(TOOLS)}."
    errs = validate(tool.spec.parameters, args)
    return ("Invalid input: " + "; ".join(errs[:8])) if errs else None


def execute_tool(ctx: ToolContext, tool_use: dict[str, Any]) -> ToolOutcome:
    name = tool_use.get("name", "")
    args = tool_use.get("input") or {}
    problem = validate_tool_input(name, args)
    if problem:
        return ToolOutcome.error(problem)
    tool = TOOLS[name]
    if tool.impl is None:
        return ToolOutcome.error(f"'{name}' can only be used once per step. Put all your questions in one call.")
    try:
        return tool.impl(ctx, args)
    except Exception as e:  # a tool bug must not end the run: the model sees the error
        log.exception("Assistant tool %s failed", name)
        return ToolOutcome.error(f"{name} failed: {type(e).__name__}: {e}")


def describe_call(tool_use: dict[str, Any]) -> str:
    """The activity row people see while the tool runs ("Searching posts for “copilot”")."""
    _load()
    name = tool_use.get("name", "")
    tool = TOOLS.get(name)
    if tool is not None and tool.label is not None:
        try:
            return tool.label(tool_use.get("input") or {})
        except Exception:  # noqa: BLE001 - a label is only decoration
            pass
    return name.replace("_", " ").capitalize()
