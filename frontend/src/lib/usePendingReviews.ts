import { useEffect, useState } from "react";
import * as api from "../api";

/** The requests still waiting that this person reviews or sent, by pendingKey; null until they are read. */
export type PendingReviews = ReadonlyMap<string, api.PendingReview> | null;

// One post version or one video, whichever stage it waits at: Marketing's approval files a new request for the Director.
export const pendingKey = (r: api.PendingReview) =>
  r.kind === "post" ? `post:${r.post_id}:${r.version_number}` : `video:${r.video_id}`;

// What is still waiting, for the pending requests cards in the open chat (`cards`: how many it has). Read when a card
// shows, when another one arrives, after the person approved or sent something back in the chat (`decided`: how many
// times), and when they come back to the tab, such as after reviewing on the Approvals page. If it can't be read, the cards show what was waiting when they were made.
export function usePendingReviews(token: string | null, cards: number, decided: number): PendingReviews {
  const [pending, setPending] = useState<PendingReviews>(null);
  useEffect(() => {
    if (!token || cards === 0) return;
    let cancelled = false;
    const read = () => {
      if (document.visibilityState === "hidden") return;
      api
        .listPendingReviews(token)
        .then((items) => {
          if (!cancelled) setPending(new Map(items.map((r) => [pendingKey(r), r])));
        })
        .catch(() => undefined);
    };
    read();
    document.addEventListener("visibilitychange", read);
    return () => {
      cancelled = true;
      document.removeEventListener("visibilitychange", read);
    };
  }, [token, cards, decided]);
  return pending;
}
