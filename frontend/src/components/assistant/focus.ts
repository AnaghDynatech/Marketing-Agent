// What the work panel shows: the posts and topics a chat has worked on, worked out from the saved messages (the
// Assistant's tool calls, its post cards and its "Go ahead?" cards) and from the live reply (the post or topic each
// tool call names, its post cards and the card waiting for the person). The latest one touched comes last.
import type { AssistantMessage } from "../../api";
import type { LiveRun } from "../../lib/agentStream";

export interface FocusPost {
  postId: number;
  /** The version made, changed or looked at last; null when a whole post was made. */
  versionNumber: number | null;
  /** Its title, from a post card (a post only looked up has none here). */
  title: string | null;
  /** How many post cards it has: each one is a change, so the panel reads the post again. */
  cards: number;
}

export type FocusTouch = { kind: "post"; postId: number; versionNumber: number | null } | { kind: "topic"; topicId: number };

export interface ChatFocus {
  /** Posts the chat touched, the latest last. */
  posts: FocusPost[];
  /** Topics the chat touched, the latest last. */
  topics: number[];
  /** What was touched last, or null in a chat that touched none. */
  last: FocusTouch | null;
}

// Tools whose post_id or topic_id says what the chat is working on (backend/agent/tools/).
const POST_TOOLS = new Set([
  "read_post",
  "check_post",
  "edit_post",
  "regenerate_version",
  "set_hashtags",
  "generate_image",
  "submit_for_review",
  "publish_post",
  "schedule_post",
  "remove_post_from_linkedin",
]);
const TOPIC_TOOLS = new Set(["read_topic", "generate_post"]);

function id(value: unknown): number | null {
  return typeof value === "number" && Number.isInteger(value) && value > 0 ? value : null;
}

export function chatFocus(messages: AssistantMessage[], live: LiveRun | null): ChatFocus {
  const posts = new Map<number, FocusPost>();
  const topics: number[] = [];
  let last: FocusTouch | null = null;

  const post = (postId: number, versionNumber: number | null, card: { title: string } | null = null) => {
    const known = posts.get(postId);
    const version = versionNumber ?? known?.versionNumber ?? null;
    posts.delete(postId); // re-added so that the order is the order of the latest touch
    posts.set(postId, {
      postId,
      versionNumber: version,
      title: card?.title ?? known?.title ?? null,
      cards: (known?.cards ?? 0) + (card ? 1 : 0),
    });
    last = { kind: "post", postId, versionNumber: version };
  };
  const topic = (topicId: number) => {
    const at = topics.indexOf(topicId);
    if (at !== -1) topics.splice(at, 1);
    topics.push(topicId);
    last = { kind: "topic", topicId };
  };

  for (const m of messages) {
    if (m.role === "assistant") {
      for (const b of m.content) {
        if (b.type !== "tool_use") continue;
        const postId = id(b.input.post_id);
        const topicId = id(b.input.topic_id);
        if (postId !== null && POST_TOOLS.has(b.name)) post(postId, id(b.input.version_number));
        else if (topicId !== null && TOPIC_TOOLS.has(b.name)) topic(topicId);
      }
    } else if (m.role === "tool") {
      if (m.meta.confirm?.name === "generate_post") {
        const topicId = id(m.meta.confirm.input.topic_id);
        if (topicId !== null) topic(topicId);
      }
      for (const card of m.meta.cards ?? []) if (card.kind === "post") post(card.post_id, card.version_number, card);
    }
  }
  if (live) {
    for (const step of live.steps) {
      for (const t of step.tools) {
        const postId = id(t.postId);
        const topicId = id(t.topicId);
        if (postId !== null && POST_TOOLS.has(t.name)) post(postId, id(t.versionNumber));
        else if (topicId !== null && TOPIC_TOOLS.has(t.name)) topic(topicId);
      }
      for (const card of step.cards) post(card.post_id, card.version_number, card);
    }
    if (live.confirm?.confirm.name === "generate_post") {
      const topicId = id(live.confirm.confirm.input.topic_id);
      if (topicId !== null) topic(topicId);
    }
  }
  return { posts: [...posts.values()], topics, last };
}

/** A short key for what was touched last, to notice when it changes. */
export function touchKey(touch: FocusTouch | null): string {
  if (!touch) return "";
  return touch.kind === "post" ? `post:${touch.postId}:${touch.versionNumber ?? ""}` : `topic:${touch.topicId}`;
}
