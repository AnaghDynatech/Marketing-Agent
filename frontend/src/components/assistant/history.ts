import { useEffect, useMemo, useState } from "react";
import * as api from "../../api";
import { parseQuote } from "./quote";
import type { Turn } from "./turns";

// The messages the up arrow brings back in the message box, as in Claude Code: the person's own, from this chat and
// before those from their other chats.

/** Oldest first, each text once, where it was used last. */
export function joinPrompts(...lists: string[][]): string[] {
  const last = new Set<string>();
  for (const text of lists.flat()) {
    const words = (parseQuote(text)?.rest ?? text).trim(); // without the paragraph it was about
    if (!words) continue;
    last.delete(words);
    last.add(words);
  }
  return [...last];
}

/** The person's messages, oldest first: their recent ones in any chat, then this chat's. */
export function usePromptHistory(token: string | null, chatId: string | null, turns: Turn[]): string[] {
  const [recent, setRecent] = useState<string[]>([]);
  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    api
      .listAssistantPrompts(token)
      .then((prompts) => {
        if (!cancelled) setRecent(prompts);
      })
      .catch(() => undefined); // the up arrow still has this chat's
    return () => {
      cancelled = true;
    };
  }, [token, chatId]);
  return useMemo(
    () => joinPrompts(recent, turns.flatMap((t) => (t.kind === "user" ? [t.text] : []))),
    [recent, turns],
  );
}
