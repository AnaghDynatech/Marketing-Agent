// The Assistant's live replies: server-sent events read over fetch() (EventSource can't send the sign-in header),
// ported from Docupilot's frontend/src/fd/lib/stream.ts. The producer is backend/agent/loop.py.
//
// A run's events are numbered. If the connection drops, followRun() reconnects up to 4 times asking only for the
// events it missed (after=<last id + 1>); a run that is no longer live (404) ends the stream, and the page reads the
// chat again.
import { assistantEventsUrl, type AssistantMessage, type AssistantQuestion } from "../api";

export type RunStatus = "done" | "waiting_user" | "stopped" | "error";

type Base<T extends string> = { type: T };

export type AgentEvent =
  | (Base<"run_started"> & { run_id: number; conversation_id: number; trigger_message_id: number | null })
  | (Base<"message_started"> & { key: string; parent_id: number | null })
  | (Base<"text_delta"> & { key: string; text: string })
  | (Base<"tool_started"> & { key: string; tool_use_id: string; name: string; label?: string })
  | (Base<"tool_call"> & { key: string; message_id: number; tool_use_id: string; name: string; label: string })
  | (Base<"tool_result"> & { key: string; message_id: number; tool_use_id: string; name: string; ok: boolean; summary: string })
  | (Base<"message_completed"> & { key: string; message_id: number; status: "complete" | "stopped"; usage?: Record<string, number> })
  | (Base<"tool_message"> & { message: AssistantMessage })
  | (Base<"questions"> & { message_id: number; tool_use_id: string; questions: AssistantQuestion[] })
  | (Base<"notebook_updated"> & { note_id: number; kind: string; title: string })
  | (Base<"notice"> & { message: string })
  | (Base<"error"> & { message: string })
  | (Base<"title"> & { conversation_id: number; title: string })
  | (Base<"run_completed"> & { run_id: number; status: RunStatus; usage?: Record<string, number> })
  | Base<"ping">;

interface SSEMessage {
  id: number | null;
  event: string;
  data: string;
}

function parseBlock(block: string): SSEMessage | null {
  if (!block.trim()) return null;
  let event = "message";
  let id: number | null = null;
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (!line || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
    else if (field === "id") {
      const n = Number(value);
      id = Number.isFinite(n) ? n : null;
    }
  }
  return data.length ? { id, event, data: data.join("\n") } : null;
}

/** Split a byte stream into SSE messages (handles \r\n and chunks cut anywhere). */
async function* parseSSE(body: ReadableStream<Uint8Array>, signal?: AbortSignal): AsyncGenerator<SSEMessage> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const onAbort = () => {
    reader.cancel().catch(() => undefined);
  };
  signal?.addEventListener("abort", onAbort);
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n?/g, "\n");
      let sep = buffer.indexOf("\n\n");
      while (sep !== -1) {
        const msg = parseBlock(buffer.slice(0, sep));
        buffer = buffer.slice(sep + 2);
        if (msg) yield msg;
        sep = buffer.indexOf("\n\n");
      }
    }
    const tail = parseBlock(buffer + decoder.decode().replace(/\r\n?/g, "\n"));
    if (tail) yield tail;
  } finally {
    signal?.removeEventListener("abort", onAbort);
    reader.releaseLock();
  }
}

export class RunGone extends Error {}

const MAX_RECONNECTS = 4;

/**
 * Read a run's events from number `after` on, calling `onEvent` for each (keep-alive pings are skipped), until the
 * run ends or `signal` aborts. Reconnects after a dropped connection. Throws RunGone when the run is not live any
 * more, or the last network error after MAX_RECONNECTS tries.
 */
export async function followRun(
  runId: number,
  token: string,
  onEvent: (event: AgentEvent, id: number) => void,
  { after = 0, signal }: { after?: number; signal?: AbortSignal } = {},
): Promise<void> {
  let next = after;
  let attempt = 0;
  while (true) {
    let ended = false;
    try {
      const res = await fetch(assistantEventsUrl(runId, next), {
        headers: { Authorization: `Bearer ${token}`, Accept: "text/event-stream" },
        signal,
      });
      if (res.status === 404) throw new RunGone("This reply is no longer live.");
      if (!res.ok || !res.body) throw new Error(`The live reply could not be read (${res.status}).`);
      for await (const msg of parseSSE(res.body, signal)) {
        let parsed: unknown;
        try {
          parsed = JSON.parse(msg.data);
        } catch {
          continue;
        }
        if (!parsed || typeof parsed !== "object") continue;
        const event = { type: msg.event, ...(parsed as object) } as AgentEvent;
        if (event.type === "ping" || msg.id === null) continue;
        next = msg.id + 1;
        attempt = 0;
        onEvent(event, msg.id);
        if (event.type === "run_completed") ended = true;
      }
      if (ended || signal?.aborted) return;
      // The stream closed without run_completed: the connection dropped. Reconnect below.
    } catch (e) {
      if (signal?.aborted || e instanceof RunGone) throw e;
      if (attempt >= MAX_RECONNECTS) throw e;
    }
    attempt += 1;
    if (attempt > MAX_RECONNECTS) throw new Error("The live reply was cut off.");
    await new Promise((resolve) => setTimeout(resolve, 400 * attempt));
    if (signal?.aborted) return;
  }
}

// ---------------------------------------------------------------------------
// The live view of a run, built from its events

export interface LiveTool {
  id: string;
  name: string;
  label: string;
  status: "running" | "ok" | "error";
  summary?: string;
}

/** One model call of the run: what it is writing, and the tools it asked for. */
export interface LiveStep {
  key: string;
  messageId: number | null;
  text: string;
  tools: LiveTool[];
  done: boolean;
  stopped: boolean;
}

export interface LiveRun {
  runId: number;
  status: "streaming" | RunStatus;
  steps: LiveStep[];
  /** Saved tool messages of this run (the page hides its own copy of them while the live view shows them). */
  toolMessageIds: number[];
  questions: { messageId: number; questions: AssistantQuestion[] } | null;
  notices: { tone: "info" | "error"; text: string }[];
}

export function newLiveRun(runId: number): LiveRun {
  return { runId, status: "streaming", steps: [], toolMessageIds: [], questions: null, notices: [] };
}

function plainName(name: string): string {
  const words = name.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function updateStep(run: LiveRun, key: string, fn: (step: LiveStep) => LiveStep): LiveRun {
  return { ...run, steps: run.steps.map((s) => (s.key === key ? fn(s) : s)) };
}

function updateTool(step: LiveStep, id: string, name: string, patch: Partial<LiveTool>): LiveStep {
  const known = step.tools.some((t) => t.id === id);
  const tools = known
    ? step.tools.map((t) => (t.id === id ? { ...t, ...patch } : t))
    : [...step.tools, { id, name, label: plainName(name), status: "running" as const, ...patch }];
  return { ...step, tools };
}

/** The live view after one more event. */
export function applyEvent(run: LiveRun, event: AgentEvent): LiveRun {
  switch (event.type) {
    case "message_started":
      if (run.steps.some((s) => s.key === event.key)) return run;
      return {
        ...run,
        steps: [...run.steps, { key: event.key, messageId: null, text: "", tools: [], done: false, stopped: false }],
      };
    case "text_delta":
      return updateStep(run, event.key, (s) => ({ ...s, text: s.text + event.text }));
    case "tool_started":
      if (event.name === "ask_user") return run; // shown as the question card, not as an activity row
      return updateStep(run, event.key, (s) =>
        updateTool(s, event.tool_use_id, event.name, event.label ? { label: event.label } : {}),
      );
    case "tool_call":
      return updateStep(run, event.key, (s) => updateTool(s, event.tool_use_id, event.name, { label: event.label }));
    case "tool_result":
      return updateStep(run, event.key, (s) =>
        updateTool(s, event.tool_use_id, event.name, { status: event.ok ? "ok" : "error", summary: event.summary }),
      );
    case "message_completed":
      return updateStep(run, event.key, (s) => ({
        ...s,
        messageId: event.message_id,
        done: true,
        stopped: event.status === "stopped",
      }));
    case "tool_message":
      return { ...run, toolMessageIds: [...run.toolMessageIds, event.message.id] };
    case "questions":
      return { ...run, questions: { messageId: event.message_id, questions: event.questions } };
    case "notice":
      return { ...run, notices: [...run.notices, { tone: "info", text: event.message }] };
    case "error":
      return { ...run, notices: [...run.notices, { tone: "error", text: event.message }] };
    case "run_completed": {
      // Stopped between steps, nothing half-written carries "Stopped before the end.": say it once here.
      const stoppedQuietly = event.status === "stopped" && !run.steps.some((s) => s.stopped && s.text);
      return {
        ...run,
        status: event.status,
        notices: stoppedQuietly ? [...run.notices, { tone: "info", text: "You stopped this reply." }] : run.notices,
        steps: run.steps.map((s) => ({
          ...s,
          done: true,
          tools: s.tools.map((t) => (t.status === "running" ? { ...t, status: "error", summary: "Not finished" } : t)),
        })),
      };
    }
    default:
      return run;
  }
}

/** Ids of the saved messages the live view already shows. */
export function liveMessageIds(run: LiveRun | null): Set<number> {
  const ids = new Set<number>(run?.toolMessageIds ?? []);
  for (const s of run?.steps ?? []) if (s.messageId !== null) ids.add(s.messageId);
  if (run?.questions) ids.add(run.questions.messageId);
  return ids;
}
