import { useEffect, useState } from "react";
import * as api from "../api";

/** The posts the Director approved, by post id, with where each one is now; null until they are read. */
export type ApprovedPosts = ReadonlyMap<number, api.SelectedContentItem> | null;

// Where the approved posts are now, for the posts cards in the open chat (`cards`: how many it has). Read when a card
// shows, after the Assistant posted, scheduled or removed one (`changes`: how many times), and when the person comes
// back to the tab. If it can't be read, the cards show where the posts were when they were made.
export function useApprovedPosts(cards: number, changes: number): ApprovedPosts {
  const [posts, setPosts] = useState<ApprovedPosts>(null);
  useEffect(() => {
    if (cards === 0) return;
    let cancelled = false;
    const read = () => {
      if (document.visibilityState === "hidden") return;
      api
        .listSelectedContent()
        .then((items) => {
          if (!cancelled) setPosts(new Map(items.map((i) => [i.post_id, i])));
        })
        .catch(() => undefined);
    };
    read();
    document.addEventListener("visibilitychange", read);
    return () => {
      cancelled = true;
      document.removeEventListener("visibilitychange", read);
    };
  }, [cards, changes]);
  return posts;
}
