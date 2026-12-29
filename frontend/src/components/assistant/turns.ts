// The chat as the page shows it: the person's messages, and the Assistant's turns made of text, activity rows
// ("Looking up recent topics · Found 6 topics"), question cards, "Go ahead?" cards, post cards and notices. Built
// from the saved messages plus the live view of the reply being written (the live view replaces the saved copies of
// the messages it covers).
import type {
  AssistantCaptionCard,
  AssistantConfirm,
  AssistantFileRef,
  AssistantMessage,
  AssistantPostCard,
  AssistantPostListCard,
  AssistantQuestion,
  AssistantReviewsCard,
  AssistantStep,
  AssistantToolActivity,
  AssistantTopicsCard,
  AssistantVideosCard,
} from "../../api";
import { liveMessageIds, type LiveDraft, type LiveRun } from "../../lib/agentStream";

export interface ActivityRow {
  id: string;
  /** The tool's name (generate_post…), when known. */
  name?: string;
  label: string;
  summary?: string;
  status: "running" | "ok" | "error" | "not_run";
  /** When it started (live rows only), for the time shown while it runs. */
  startedAt?: number;
  /** An edit's words while it is written (live rows only). */
  draft?: LiveDraft;
  /** The Content, Research or Video Agent's steps: the last one is running while the row runs. */
  steps?: AssistantStep[];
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
      /** Files the person sent as (or with) their reply. */
      files?: AssistantFileRef[];
    }
  | {
      kind: "confirm";
      key: string;
      messageId: number;
      confirm: AssistantConfirm;
      /** Waiting for Go ahead or Not now. */
      pending: boolean;
      /** Files the person sent instead of pressing a button. */
      files?: AssistantFileRef[];
    }
  | { kind: "posts"; key: string; cards: AssistantPostCard[] }
  | { kind: "topics"; key: string; card: AssistantTopicsCard }
  | { kind: "videos"; key: string; card: AssistantVideosCard }
  | { kind: "caption"; key: string; card: AssistantCaptionCard }
  | { kind: "reviews"; key: string; card: AssistantReviewsCard }
  | { kind: "post_list"; key: string; card: AssistantPostListCard }
  | { kind: "notice"; key: string; tone: "info" | "error"; text: string };

export type Turn =
  | { kind: "user"; key: string; text: string; at: string | null; files: AssistantFileRef[] }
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

function addTopics(segments: Segment[], key: string, cards: AssistantTopicsCard[]) {
  cards.forEach((card, i) => segments.push({ kind: "topics", key: `${key}-${i}`, card }));
}

function addVideos(segments: Segment[], key: string, cards: (AssistantVideosCard | AssistantCaptionCard)[]) {
  cards.forEach((card, i) =>
    segments.push(
      card.kind === "videos" ? { kind: "videos", key: `${key}-${i}`, card } : { kind: "caption", key: `${key}-${i}`, card },
    ),
  );
}

function addReviews(segments: Segment[], key: string, cards: AssistantReviewsCard[]) {
  cards.forEach((card, i) => segments.push({ kind: "reviews", key: `${key}-${i}`, card }));
}

function addPostLists(segments: Segment[], key: string, cards: AssistantPostListCard[]) {
  cards.forEach((card, i) => segments.push({ kind: "post_list", key: `${key}-${i}`, card }));
}

const allSegments = (turns: Turn[]) => turns.flatMap((t) => (t.kind === "assistant" ? t.segments : []));

/** How many pending requests cards the chat shows. */
export function reviewCardCount(turns: Turn[]): number {
  return allSegments(turns).filter((s) => s.kind === "reviews").length;
}

/** How many cards with posts to look at or pick from the chat shows. */
export function postListCount(turns: Turn[]): number {
  return allSegments(turns).filter((s) => s.kind === "post_list").length;
}

/** How many times the Assistant posted, scheduled or removed a post in this chat. */
export function linkedinChanges(turns: Turn[]): number {
  return allSegments(turns)
    .flatMap((s) => (s.kind === "posts" ? s.cards : []))
    .filter((c) => c.action === "posted" || c.action === "scheduled" || c.action === "removed").length;
}

/** The videos' ids in every videos, caption or pending requests card shown in the chat, card by card. */
export function cardVideoIds(turns: Turn[]): number[][] {
  return allSegments(turns).flatMap((s) => {
    if (s.kind === "videos") return [s.card.videos.map((v) => v.id)];
    if (s.kind === "reviews") return [s.card.items.flatMap((i) => (i.video_id === null ? [] : [i.video_id]))];
    return s.kind === "caption" ? [[s.card.video.id]] : [];
  });
}

export function buildTurns(
  messages: AssistantMessage[],
  live: LiveRun | null,
  notices: { tone: "info" | "error"; text: string }[] = [],
  /** A message is on its way to the server: "Thinking…" shows under it already. */
  sending = false,
): Turn[] {
  const hidden = liveMessageIds(live);
  const shown = messages.filter((m) => !hidden.has(m.id));
  // What each tool call did, from the tool messages that follow the calls.
  const results = new Map<string, AssistantToolActivity>();
  for (const m of shown) {
    if (m.role !== "tool") continue;
    for (const [id, t] of Object.entries(m.meta.tools ?? {})) results.set(id, t);
  }
  // Actions that waited for a go-ahead show with their card (in the tool message), not among the other calls.
  const held = new Set<string>();
  for (const m of messages) if (m.role === "tool" && m.meta.confirm) held.add(m.meta.confirm.tool_use_id);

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
      turns.push({ kind: "user", key: `m${m.id}`, text, at: m.created_at, files: m.meta.files ?? [] });
      continue;
    }
    const segments = assistantTurn(`t${m.id}`);
    if (m.role === "assistant") {
      const rows: ActivityRow[] = [];
      m.content.forEach((b, i) => {
        if (b.type === "text" && b.text.trim()) {
          addRows(segments, `a${m.id}-${i}`, rows.splice(0));
          segments.push({ kind: "text", key: `x${m.id}-${i}`, text: b.text, stopped: m.status === "stopped" });
        } else if (b.type === "tool_use" && b.name !== "ask_user" && !held.has(b.id)) {
          const r = results.get(b.id);
          rows.push({
            id: b.id,
            name: b.name,
            label: r?.label ?? plainName(b.name),
            summary: r?.summary,
            status: r ? (r.ok ? "ok" : "error") : "not_run",
            steps: r?.steps,
          });
        }
      });
      addRows(segments, `a${m.id}`, rows);
    } else if (m.role === "tool") {
      if (m.meta.questions?.length) {
        segments.push({
          kind: "questions",
          key: `q${m.id}`,
          messageId: m.id,
          questions: m.meta.questions,
          pending: m.status === "pending",
          answers: m.meta.answers,
          note: m.meta.answer_note,
          files: m.meta.files,
        });
      }
      const action = m.meta.confirm;
      if (action) {
        segments.push({
          kind: "confirm",
          key: `c${m.id}`,
          messageId: m.id,
          confirm: action,
          pending: m.status === "pending" && !action.decision,
          files: m.meta.questions?.length ? undefined : m.meta.files,
        });
        // Once allowed and run: its row, on its own under the card.
        const r = m.meta.tools?.[action.tool_use_id];
        if (r) {
          segments.push({
            kind: "activity",
            key: `ca${m.id}`,
            rows: [
              {
                id: action.tool_use_id,
                name: action.name,
                label: r.label,
                summary: r.summary,
                status: r.ok ? "ok" : "error",
                steps: r.steps,
              },
            ],
          });
        }
      }
      const cards = m.meta.cards ?? [];
      const posts = cards.filter((c) => c.kind === "post");
      if (posts.length) segments.push({ kind: "posts", key: `p${m.id}`, cards: posts });
      addTopics(segments, `tc${m.id}`, cards.filter((c) => c.kind === "topics"));
      addVideos(segments, `vc${m.id}`, cards.filter((c) => c.kind === "videos" || c.kind === "caption"));
      addReviews(segments, `rc${m.id}`, cards.filter((c) => c.kind === "reviews"));
      addPostLists(segments, `pl${m.id}`, cards.filter((c) => c.kind === "post_list"));
    }
  }

  // Until the reply's first step comes.
  const thinking: Segment = { kind: "text", key: "thinking", text: "", streaming: true };
  if (sending && !live) assistantTurn("sending").push(thinking);

  if (live) {
    const segments = assistantTurn(`live${live.runId}`);
    if (live.status === "streaming" && !live.steps.length && !live.questions && !live.confirm) segments.push(thinking);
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
        step.tools.map((t) => ({
          id: t.id,
          name: t.name,
          label: t.label,
          summary: t.summary,
          status: t.status,
          startedAt: t.startedAt,
          draft: t.draft,
          steps: t.progress,
        })),
      );
      if (step.cards.length) segments.push({ kind: "posts", key: `lp${step.key}`, cards: step.cards });
      addTopics(segments, `lt${step.key}`, step.topicCards);
      addVideos(segments, `lv${step.key}`, step.videoCards);
      addReviews(segments, `lr${step.key}`, step.reviewCards);
      addPostLists(segments, `ll${step.key}`, step.postListCards);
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
    if (live.confirm) {
      segments.push({
        kind: "confirm",
        key: `lc${live.confirm.messageId}`,
        messageId: live.confirm.messageId,
        confirm: live.confirm.confirm,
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
