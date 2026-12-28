import { useEffect, useRef } from "react";
import * as api from "../api";

const CHECK_AFTER_MS = 2 * 60_000; // the app looks this long after the scheduled time (backend/agent/schedule_check.py)
const KEEP_LOOKING_MS = 15 * 60_000; // …and tells within a minute or so, later when a video is still uploading
const LOOK_EVERY_MS = 20_000;

/** The messages that say whether a scheduled post or video went out. */
export function scheduleChecks(messages: api.AssistantMessage[]): api.AssistantScheduleCheck[] {
  return messages.flatMap((m) => (m.meta.schedule_check ? [m.meta.schedule_check] : []));
}

/** When the app looks at each post and video scheduled in this chat that it hasn't told about yet. Only what was done
 * last counts: one that was posted or scheduled again since is not waited for at its old time. */
export function checksToCome(messages: api.AssistantMessage[]): number[] {
  const times = new Map<string, number | null>();
  for (const m of messages) {
    for (const card of m.meta.cards ?? []) {
      if (card.kind === "caption") {
        if (card.made === "scheduled") times.set(`video ${card.video.id}`, Date.parse(card.scheduled_for ?? "") || null);
        else if (card.made === "posting" || card.made === "removed") times.set(`video ${card.video.id}`, null);
      } else if (card.kind === "post") {
        if (card.action === "scheduled") times.set(`post ${card.post_id}`, Date.parse(card.scheduled_for ?? "") || null);
        else if (card.action === "posted" || card.action === "removed") times.set(`post ${card.post_id}`, null);
      }
    }
    const told = m.meta.schedule_check;
    const key = told && `${told.kind} ${told.id}`;
    if (key && times.get(key) === Date.parse(told.scheduled_for)) times.set(key, null);
  }
  return [...times.values()].flatMap((at) => (at === null ? [] : [at + CHECK_AFTER_MS]));
}

// The app writes "I checked: …" in the chat by itself, two minutes after a time that was set there. While the chat is
// open it is read again from then on until that message is in it. Nothing is asked before that time, while a reply is
// being written (`busy`), or while the tab is hidden: coming back to the tab looks at once.
export function useScheduleChecks(
  token: string | null,
  chat: api.AssistantChatDetail | null,
  busy: boolean,
  onTold: (fresh: api.AssistantChatDetail) => void,
) {
  const now = useRef({ busy, onTold, chat });
  useEffect(() => {
    now.current = { busy, onTold, chat };
  });
  const chatId = chat?.id ?? null;
  const due = chat ? checksToCome(chat.messages).join(",") : "";
  useEffect(() => {
    if (!token || chatId === null || !due) return;
    const times = due.split(",").map(Number);
    let cancelled = false;
    let reading = false;
    let lastLook = Date.now(); // the chat was read just now
    const look = () => {
      const t = Date.now();
      const wanted = times.some((at) => t >= at && lastLook < at + KEEP_LOOKING_MS);
      if (!wanted || reading || now.current.busy || document.visibilityState === "hidden") return;
      reading = true;
      lastLook = t;
      api
        .getAssistantChat(token, chatId)
        .then((fresh) => {
          const shown = now.current.chat;
          if (cancelled || now.current.busy || !shown) return;
          if (scheduleChecks(fresh.messages).length > scheduleChecks(shown.messages).length) now.current.onTold(fresh);
        })
        .catch(() => undefined) // the next look tries again
        .finally(() => {
          reading = false;
        });
    };
    const timer = window.setInterval(look, LOOK_EVERY_MS);
    document.addEventListener("visibilitychange", look);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", look);
    };
  }, [token, chatId, due]);
}
