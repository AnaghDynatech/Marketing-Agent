// What the person just sent, shown in the chat at once: the server takes a few seconds to save it (its database is
// remote). It is replaced by the saved message, or taken away again when it couldn't be sent.
import type { AssistantFileRef, AssistantMessage } from "../../api";

/** What was sent: words (with files), answers to the waiting questions, or Go ahead / Not now. */
export interface Reply {
  text?: string;
  files?: AssistantFileRef[];
  answers?: Record<string, string>;
  approved?: boolean;
}

export interface Outgoing {
  message: AssistantMessage;
  /** It came from the message box: its files and the quoted paragraph went with it. */
  fromBox: boolean;
}

const NEW_ID = -1; // the server gives the real one

/** The reply as the chat will hold it: a new message, or `leaf`, the message that waits for it, filled in. The server
 * takes words sent while something waits the same way (backend/agent/turns.py begin_turn). */
export function outgoingMessage(leaf: AssistantMessage | undefined, reply: Reply): AssistantMessage {
  const text = reply.text?.trim() ?? "";
  const files = reply.files?.length ? { files: reply.files } : {};
  if (leaf?.role === "tool" && leaf.status === "pending") {
    const { confirm } = leaf.meta;
    if (confirm && !confirm.decision) {
      const decision = reply.approved ? ("approved" as const) : ("declined" as const);
      return { ...leaf, meta: { ...leaf.meta, ...files, confirm: { ...confirm, decision, note: text } } };
    }
    if (leaf.meta.questions?.length) {
      const answers = reply.answers ?? {};
      return { ...leaf, status: "complete", meta: { ...leaf.meta, ...files, answers, answer_note: text } };
    }
  }
  return {
    id: NEW_ID,
    parent_id: leaf?.id ?? null,
    role: "user",
    content: text ? [{ type: "text", text }] : [],
    status: "complete",
    meta: files,
    created_at: new Date().toISOString(),
  };
}

/** The chat's messages with the one on its way. */
export function withOutgoing(messages: AssistantMessage[], outgoing: Outgoing | null): AssistantMessage[] {
  if (!outgoing) return messages;
  const { message } = outgoing;
  return messages.some((m) => m.id === message.id)
    ? messages.map((m) => (m.id === message.id ? message : m))
    : [...messages, message];
}
