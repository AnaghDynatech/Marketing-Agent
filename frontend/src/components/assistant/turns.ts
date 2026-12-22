// The chat as the page shows it: the person's messages, and the Assistant's turns made of text, activity rows
// ("Looking up recent topics · Found 6 topics"), question cards and notices. Built from the saved messages plus the
// live view of the reply being written (the live view replaces the saved copies of the messages it covers).
import type { AssistantMessage, AssistantQuestion } from "../../api";
import { liveMessageIds, type LiveRun } from "../../lib/agentStream";

export interface ActivityRow {
  id: string;
  label: string;
  summary?: string;
  status: "running" | "ok" | "error" | "not_run";
}

export type Segment =
  | { kind: "text"; key: string; text: string; streaming?: boolean; stopped?: boolean }
  | { kind: "activity"; key: string; rows: ActivityRow[] }
  | {
      kind: "questions";
      key: string;
      messageId: number;
      questions: AssistantQuestion[];
      pending: boolean;
      answers?: Record<string, string>;
      note?: string;
    }
  | { kind: "notice"; key: string; tone: "info" | "error"; text: string };

export type Turn =
  | { kind: "user"; key: string; text: string; at: string | null }
  | { kind: "assistant"; key: string; segments: Segment[] };

function plainName(name: string): string {
  const words = name.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function addRows(segments: Segment[], key: string, rows: ActivityRow[]) {
  if (!rows.length) return;
  const last = segments[segments.length - 1];
  if (last?.kind === "activity") last.rows.push(...rows);
  else segments.push({ kind: "activity", key, rows: [...rows] });
}

export function buildTurns(
  messages: AssistantMessage[],
  live: LiveRun | null,
  notices: { tone: "info" | "error"; text: string }[] = [],
): Turn[] {
  const hidden = liveMessageIds(live);
  const shown = messages.filter((m) => !hidden.has(m.id));
  // What each tool call did, from the tool messages that follow the calls.
  const results = new Map<string, { label: string; summary: string; ok: boolean }>();
  for (const m of shown) {
    if (m.role !== "tool") continue;
    for (const [id, t] of Object.entries(m.meta.tools ?? {})) results.set(id, t);
  }

  const turns: Turn[] = [];
  const assistantTurn = (key: string) => {
    const last = turns[turns.length - 1];
    if (last?.kind === "assistant") return last.segments;
    const turn: Turn = { kind: "assistant", key, segments: [] };
    turns.push(turn);
    return turn.segments;
  };

  for (const m of shown) {
    if (m.role === "user") {
      const text = m.content.map((b) => (b.type === "text" ? b.text : "")).join("");
      turns.push({ kind: "user", key: `m${m.id}`, text, at: m.created_at });
      continue;
    }
    const segments = assistantTurn(`t${m.id}`);
    if (m.role === "assistant") {
      const rows: ActivityRow[] = [];
      m.content.forEach((b, i) => {
        if (b.type === "text" && b.text.trim()) {
          addRows(segments, `a${m.id}-${i}`, rows.splice(0));
          segments.push({ kind: "text", key: `x${m.id}-${i}`, text: b.text, stopped: m.status === "stopped" });
        } else if (b.type === "tool_use" && b.name !== "ask_user") {
          const r = results.get(b.id);
          rows.push({
            id: b.id,
            label: r?.label ?? plainName(b.name),
            summary: r?.summary,
            status: r ? (r.ok ? "ok" : "error") : "not_run",
          });
        }
      });
      addRows(segments, `a${m.id}`, rows);
    } else if (m.role === "tool" && m.meta.questions?.length) {
      segments.push({
        kind: "questions",
        key: `q${m.id}`,
        messageId: m.id,
        questions: m.meta.questions,
        pending: m.status === "pending",
        answers: m.meta.answers,
        note: m.meta.answer_note,
      });
    }
  }

  if (live) {
    const segments = assistantTurn(`live${live.runId}`);
    for (const step of live.steps) {
      if (step.text.trim() || (!step.done && !step.tools.length)) {
        segments.push({
          kind: "text",
          key: `l${step.key}`,
          text: step.text,
          streaming: !step.done,
          stopped: step.stopped,
        });
      }
      addRows(
        segments,
        `la${step.key}`,
        step.tools.map((t) => ({ id: t.id, label: t.label, summary: t.summary, status: t.status })),
      );
    }
    if (live.questions) {
      segments.push({
        kind: "questions",
        key: `lq${live.questions.messageId}`,
        messageId: live.questions.messageId,
        questions: live.questions.questions,
        pending: true,
      });
    }
    live.notices.forEach((n, i) => segments.push({ kind: "notice", key: `ln${i}`, tone: n.tone, text: n.text }));
  }

  if (notices.length) {
    const segments = assistantTurn("notices");
    notices.forEach((n, i) => segments.push({ kind: "notice", key: `n${i}`, tone: n.tone, text: n.text }));
  }
  return turns;
}
