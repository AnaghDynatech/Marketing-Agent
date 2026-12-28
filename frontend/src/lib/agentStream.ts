// The Assistant's live replies: server-sent events read over fetch() (EventSource can't send the sign-in header),
// ported from Docupilot's frontend/src/fd/lib/stream.ts. The producer is backend/agent/loop.py.
//
// A run's events are numbered. If the connection drops, followRun() reconnects up to 4 times asking only for the
// events it missed (after=<last id + 1>); a run that is no longer live (404) ends the stream, and the page reads the
// chat again.
import {
  assistantEventsUrl,
  type AssistantCaptionCard,
  type AssistantCard,
  type AssistantConfirm,
  type AssistantMessage,
  type AssistantPostCard,
  type AssistantPostListCard,
  type AssistantReviewsCard,
  type AssistantQuestion,
  type AssistantStep,
  type AssistantTopicsCard,
  type AssistantVideosCard,
} from "../api";

export type RunStatus = "done" | "waiting_user" | "stopped" | "error";

/** Tools that make or change something (a post, a content setting, new topics); the others only look things up. A
 * running one can take minutes. A post being made can't be cut off halfway; the Research and Video Agents stop at their next
 * step. */
export const ACTION_TOOLS: ReadonlySet<string> = new Set([
  "generate_post",
  "edit_post",
  "regenerate_version",
  "set_hashtags",
  "generate_image",
  "submit_for_review",
  "publish_post",
  "schedule_post",
  "remove_post_from_linkedin",
  "change_content_setting",
  "run_research",
  "run_video_agent",
  "save_videos",
  "write_video_caption",
  "submit_video_for_review",
  "post_video",
  "schedule_video",
  "remove_video_from_linkedin",
]);

type Base<T extends string> = { type: T };

export type AgentEvent =
  | (Base<"run_started"> & { run_id: number; conversation_id: number; trigger_message_id: number | null })
  | (Base<"message_started"> & { key: string; parent_id: number | null })
  | (Base<"text_delta"> & { key: string; text: string })
  | (Base<"tool_started"> & { key: string; tool_use_id: string; name: string; label?: string })
  | (Base<"tool_call"> & {
      key: string;
      message_id: number;
      tool_use_id: string;
      name: string;
      label: string;
      /** The post (and version) or topic the tool works on, when its input names one. */
      post_id?: number;
      version_number?: number;
      topic_id?: number;
    })
  | (Base<"tool_result"> & { key: string; message_id: number; tool_use_id: string; name: string; ok: boolean; summary: string })
  | (Base<"message_completed"> & { key: string; message_id: number; status: "complete" | "stopped"; usage?: Record<string, number> })
  | (Base<"tool_message"> & { message: AssistantMessage })
  | (Base<"questions"> & { message_id: number; tool_use_id: string; questions: AssistantQuestion[] })
  | (Base<"confirm"> & { message_id: number; tool_use_id: string; confirm: AssistantConfirm })
  | (Base<"card"> & { key: string; tool_use_id: string; card: AssistantCard })
  // A step of the Research, Content or Video Agent starts, and then what came out of it (backend/agent/tools/registry.py).
  | (Base<"progress"> & { key: string | null; tool_use_id: string | null; step: string; text: string })
  | (Base<"progress_note"> & { key: string | null; tool_use_id: string | null; note: string })
  // An edit's words while the editor writes them (backend/agent/tools/posts.py t_edit_post): the whole text so far.
  | (Base<"draft"> & {
      key: string | null;
      tool_use_id: string | null;
      post_id: number;
      version_number: number;
      paragraph: number | null;
      new_version: boolean;
      text: string;
      done: boolean;
      /** Set when the edit broke caption rules and the editor is writing it once more: the rules, in short. */
      fixing?: string;
    })
  // A note saved or changed (note_id), or a content setting changed (setting).
  | (Base<"notebook_updated"> & { note_id?: number; kind?: string; title?: string; setting?: string })
  // The Assistant selected topics for the person, or took some off.
  | Base<"selection_updated">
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
  /** When the row appeared (Date.now()), for the time shown while an action runs. */
  startedAt: number;
  /** The post (and version) or topic it works on (the work panel follows it while the reply is written). */
  postId?: number;
  versionNumber?: number;
  topicId?: number;
  /** An edit's words as they are written (kept after it finishes, until the post is read again). */
  draft?: LiveDraft;
  /** The steps the Research, Content or Video Agent has started, in order; the last one is running while the tool runs. */
  progress?: AssistantStep[];
}

/** What an edit (edit_post) has written so far: shown on its row in the chat and in the Post tab. */
export interface LiveDraft {
  postId: number;
  /** The version the change starts from. */
  versionNumber: number;
  /** The paragraph being rewritten (1 = the first line), or null when the whole caption is. */
  paragraph: number | null;
  /** Saved as a new version (the version it starts from stays as it is). */
  newVersion: boolean;
  /** The words so far: the paragraph's new text, or the whole new caption. */
  text: string;
  /** All written; the rest of the reply (where each line comes from) is still coming, then it is checked and saved. */
  done: boolean;
  /** The edit broke caption rules (in short) and is being written once more. */
  fixing?: string;
}

/** One model call of the run: what it is writing, and the tools it asked for. */
export interface LiveStep {
  key: string;
  messageId: number | null;
  text: string;
  tools: LiveTool[];
  /** Posts this step's tools made or changed. */
  cards: AssistantPostCard[];
  /** Topics a Research Agent run found (or today's saved ones). */
  topicCards: AssistantTopicsCard[];
  /** Videos a Video Agent run kept, or ones being saved, and captions written for videos. */
  videoCards: (AssistantVideosCard | AssistantCaptionCard)[];
  /** Approval requests waiting for the person, or sent by them. */
  reviewCards: AssistantReviewsCard[];
  /** Posts to look at, or to pick one from. */
  postListCards: AssistantPostListCard[];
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
  /** The action waiting for the person's go-ahead. */
  confirm: { messageId: number; confirm: AssistantConfirm } | null;
  notices: { tone: "info" | "error"; text: string }[];
}

export function newLiveRun(runId: number): LiveRun {
  return { runId, status: "streaming", steps: [], toolMessageIds: [], questions: null, confirm: null, notices: [] };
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
    : [...step.tools, { id, name, label: plainName(name), status: "running" as const, startedAt: Date.now(), ...patch }];
  return { ...step, tools };
}

/** The live view after one more event. */
export function applyEvent(run: LiveRun, event: AgentEvent): LiveRun {
  switch (event.type) {
    case "message_started":
      if (run.steps.some((s) => s.key === event.key)) return run;
      return {
        ...run,
        steps: [
          ...run.steps,
          {
            key: event.key,
            messageId: null,
            text: "",
            tools: [],
            cards: [],
            topicCards: [],
            videoCards: [],
            reviewCards: [],
            postListCards: [],
            done: false,
            stopped: false,
          },
        ],
      };
    case "text_delta":
      return updateStep(run, event.key, (s) => ({ ...s, text: s.text + event.text }));
    case "tool_started":
      if (event.name === "ask_user") return run; // shown as the question card, not as an activity row
      return updateStep(run, event.key, (s) =>
        updateTool(s, event.tool_use_id, event.name, event.label ? { label: event.label } : {}),
      );
    case "tool_call":
      return updateStep(run, event.key, (s) =>
        updateTool(s, event.tool_use_id, event.name, {
          label: event.label,
          ...(event.post_id !== undefined ? { postId: event.post_id } : {}),
          ...(event.version_number !== undefined ? { versionNumber: event.version_number } : {}),
          ...(event.topic_id !== undefined ? { topicId: event.topic_id } : {}),
        }),
      );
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
    case "card": {
      const card = event.card;
      return updateStep(run, event.key, (s) => {
        if (card.kind === "topics") return { ...s, topicCards: [...s.topicCards, card] };
        if (card.kind === "videos" || card.kind === "caption") return { ...s, videoCards: [...s.videoCards, card] };
        if (card.kind === "reviews") return { ...s, reviewCards: [...s.reviewCards, card] };
        if (card.kind === "post_list") return { ...s, postListCards: [...s.postListCards, card] };
        return { ...s, cards: [...s.cards, card] };
      });
    }
    case "progress": {
      const { key, tool_use_id: id, text } = event;
      if (!key || !id) return run;
      return updateStep(run, key, (s) => ({
        ...s,
        tools: s.tools.map((t) => (t.id === id ? { ...t, progress: [...(t.progress ?? []), { text }] } : t)),
      }));
    }
    case "progress_note": {
      const { key, tool_use_id: id, note } = event;
      if (!key || !id) return run;
      return updateStep(run, key, (s) => ({
        ...s,
        tools: s.tools.map((t) =>
          t.id === id ? { ...t, progress: t.progress?.map((p, i, all) => (i === all.length - 1 ? { ...p, note } : p)) } : t,
        ),
      }));
    }
    case "draft": {
      const id = event.tool_use_id;
      if (!id) return run;
      const draft: LiveDraft = {
        postId: event.post_id,
        versionNumber: event.version_number,
        paragraph: event.paragraph,
        newVersion: event.new_version,
        text: event.text,
        done: event.done,
        fixing: event.fixing,
      };
      return {
        ...run,
        steps: run.steps.map((s) =>
          s.tools.some((t) => t.id === id) ? { ...s, tools: s.tools.map((t) => (t.id === id ? { ...t, draft } : t)) } : s,
        ),
      };
    }
    case "tool_message":
      return { ...run, toolMessageIds: [...run.toolMessageIds, event.message.id] };
    case "questions":
      return { ...run, questions: { messageId: event.message_id, questions: event.questions } };
    case "confirm":
      // The held action shows as the "Go ahead?" card, not as a row that never finishes.
      return {
        ...run,
        confirm: { messageId: event.message_id, confirm: event.confirm },
        steps: run.steps.map((s) => ({ ...s, tools: s.tools.filter((t) => t.id !== event.tool_use_id) })),
      };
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
  if (run?.confirm) ids.add(run.confirm.messageId);
  return ids;
}
