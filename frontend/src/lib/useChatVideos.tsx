import { useCallback, useEffect, useMemo, useState } from "react";
import * as api from "../api";
import type { ReviewDecision } from "../components/useReviewDecision";
import { useSavedVideoDialogs } from "../components/useSavedVideoDialogs";
import { withVideos } from "./savedVideos";
import { useSaveProgress } from "./useSaveProgress";
import { useStartSave } from "./useStartSave";

/** Where the videos in the chat's cards are now, and what can be done with them. */
export interface ChatVideos {
  byId: ReadonlyMap<number, api.VideoItem>;
  /** All of them were read: a video missing from byId is no longer kept. */
  loaded: boolean;
  failed: boolean;
  startingIds: ReadonlySet<number>;
  onRetry: () => void;
  onSave: (video: api.VideoItem) => void;
  onPreview: (video: api.VideoItem) => void;
  /** Both ask before anything is posted or scheduled. */
  onPost: (video: api.VideoItem) => void;
  onSchedule: (video: api.VideoItem) => void;
  /** Takes a posted video off LinkedIn, after asking (Marketing Head, Director, Admin). */
  onRemove?: (video: api.VideoItem) => void;
  /** Shows the caption and asks before it sends the video for approval. */
  onSend: (video: api.VideoItem) => void;
}

const LOOKUP_LIMIT = 100; // the most videos one lookup answers for
const POSTING_CHECK_MS = 5000; // how often a video being posted on LinkedIn is read again (posting takes minutes)

// The videos of every videos or caption card in the open chat (their ids, card by card), read together, so a video saved from one card (or by the
// Assistant) shows the same in all of them. Read again when another card arrives, and when the person approved something
// or sent it back (`decision`). Render `dialogs` once in the page.
export function useChatVideos(token: string | null, cards: number[][], decision: ReviewDecision) {
  const [read, setRead] = useState<{ key: string; failed: boolean } | null>(null);
  const [data, setData] = useState<{ items: api.VideoItem[] } | null>(null);
  const [again, setAgain] = useState(0);

  const showFresh = useCallback((fresh: api.VideoItem[]) => setData((d) => withVideos(d, fresh)), []);
  const { startingIds, saveVideo } = useStartSave(token, showFresh);
  const { openPreview, openPost, openSchedule, openSend, openRemove, mayRemove, dialogs } = useSavedVideoDialogs(
    token,
    showFresh,
    decision,
  );
  const { decided } = decision;
  useSaveProgress(token, data?.items ?? [], setData);

  // One entry per card, so a second card with the same videos (the Assistant just saved them) reads them again.
  const key = cards.map((ids) => ids.join(",")).join("|");
  useEffect(() => {
    // The newest cards' videos first, when there are more than one lookup answers for.
    const ids = [...new Set(key.split(/[|,]/).filter(Boolean).reverse().map(Number))].slice(0, LOOKUP_LIMIT);
    if (!token || ids.length === 0) return;
    let cancelled = false;
    api
      .lookupVideos(token, ids)
      .then(({ items }) => {
        if (cancelled) return;
        setData({ items });
        setRead({ key, failed: false });
      })
      .catch(() => {
        if (!cancelled) setRead({ key, failed: true });
      });
    return () => {
      cancelled = true;
    };
  }, [token, key, again, decided]);

  const items = data?.items;
  const postingKey = (items ?? [])
    .filter((v) => v.saved?.review_stage !== "posted" && v.saved?.publish_attempt?.state === "Sending")
    .map((v) => v.id)
    .join(",");
  useEffect(() => {
    if (!token || !postingKey) return;
    let stopped = false;
    const timer = window.setInterval(() => {
      api
        .lookupVideos(token, postingKey.split(",").map(Number))
        .then(({ items: fresh }) => {
          if (!stopped) showFresh(fresh);
        })
        .catch(() => undefined); // tried again on the next tick
    }, POSTING_CHECK_MS);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [token, postingKey, showFresh]);

  const known = read?.key === key;
  // While a new card's videos are read, the ones already known stay as they are.
  const byId = useMemo(() => new Map((items ?? []).map((v) => [v.id, v])), [items]);
  const videos: ChatVideos = {
    byId,
    loaded: known && !read.failed,
    failed: known && read.failed,
    startingIds,
    onRetry: () => {
      setRead(null);
      setAgain((n) => n + 1);
    },
    onSave: (video) => void saveVideo(video),
    onPreview: openPreview,
    onPost: openPost,
    onSchedule: openSchedule,
    onRemove: mayRemove ? openRemove : undefined,
    onSend: openSend,
  };
  return { videos, dialogs };
}
