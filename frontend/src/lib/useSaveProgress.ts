import { useEffect, useRef, type Dispatch, type SetStateAction } from "react";
import * as api from "../api";
import { notify } from "./notify";
import {
  DONE_HOLD_MS,
  LOOKUP_AGAIN_MS,
  PROGRESS_POLL_MS,
  doneProgress,
  withProgress,
  withVideos,
} from "./savedVideos";

// While a video in the loaded list is saving in the background, checks its progress about every second (the API
// answers from memory, at once) and shows it in place. When a save stops running, its video is read again to show how
// it ended: a finished one fills its bar to 100% first, then offers Preview and Post, with a toast. `onEnded` hears of
// the saves that ended (after they are shown), such as to refresh counts.
export function useSaveProgress<T extends { items: api.VideoItem[] }>(
  token: string | null,
  items: api.VideoItem[],
  setData: Dispatch<SetStateAction<T | null>>,
  onEnded?: (ended: api.VideoItem[]) => void,
) {
  const savingKey = items
    .flatMap((v) => (v.saved?.status === "saving" ? [`${v.id}:${v.saved.id}`] : []))
    .join(",");
  const announced = useRef(new Set<number>()); // saved ids whose ending was announced in a toast
  const endedRef = useRef(onEnded);
  useEffect(() => {
    endedRef.current = onEnded;
  });

  useEffect(() => {
    if (!token || !savingKey) return;
    const signedIn = token;
    const saves = savingKey.split(",").map((pair) => {
      const [videoId, savedId] = pair.split(":").map(Number);
      return { videoId, savedId };
    });
    const lookedUp = new Map<number, number>(); // saved id -> when its video was last read
    const doneSince = new Map<number, number>(); // saved id -> when it first showed 100%
    const timers: ReturnType<typeof setTimeout>[] = [];
    let cancelled = false;

    function announce(video: api.VideoItem) {
      const saved = video.saved;
      if (!saved || announced.current.has(saved.id)) return;
      announced.current.add(saved.id);
      if (saved.status === "ready") {
        notify.success({ title: "Video saved", message: `“${video.title}” is ready to preview and post on LinkedIn.` });
      } else if (saved.status === "failed") {
        notify.error({ title: "Could not save the video", message: saved.error ?? "Try again." });
      }
    }

    async function check() {
      try {
        const { items: states } = await api.getSaveProgress(signedIn, saves.map((s) => s.savedId));
        if (cancelled) return;
        const running = new Map<number, api.SaveProgress>();
        const finished = new Map<number, api.SaveProgress>(); // recorded: 100% while its video is read again
        for (const state of states) {
          if (state.running && state.progress) running.set(state.id, state.progress);
          else if (state.progress?.stage === "done") {
            finished.set(state.id, state.progress);
            if (!doneSince.has(state.id)) doneSince.set(state.id, Date.now());
          }
        }
        setData((d) => withProgress(d, new Map([...running, ...finished])));

        const now = Date.now();
        const stopped = saves.filter(
          (s) => !running.has(s.savedId) && now - (lookedUp.get(s.savedId) ?? 0) >= LOOKUP_AGAIN_MS,
        );
        if (stopped.length > 0) {
          for (const s of stopped) lookedUp.set(s.savedId, now);
          const { items: fresh } = await api.lookupVideos(signedIn, stopped.map((s) => s.videoId));
          if (cancelled) return;
          // Ended: finished, failed, or deleted meanwhile (its video comes back without a saved copy).
          const ended = fresh.filter((v) => v.saved?.status !== "saving");
          // A finished save shows 100% for a moment before it changes (counting from when the API said done).
          const done = new Map<number, api.SaveProgress>();
          for (const v of ended) if (v.saved?.status === "ready") done.set(v.saved.id, doneProgress(v.saved));
          const shownAt = Date.now();
          for (const id of done.keys()) if (!doneSince.has(id)) doneSince.set(id, shownAt);
          const hold = Math.max(0, ...[...done.keys()].map((id) => DONE_HOLD_MS - (shownAt - (doneSince.get(id) ?? shownAt))));
          setData((d) => withProgress(d, done));
          if (ended.length > 0) {
            timers.push(
              setTimeout(() => {
                ended.forEach(announce);
                setData((d) => withVideos(d, ended));
                endedRef.current?.(ended);
              }, hold),
            );
          }
        }
      } catch {
        // A missed check changes nothing: the next one asks again.
      }
      if (!cancelled) timers.push(setTimeout(check, PROGRESS_POLL_MS));
    }
    void check();
    return () => {
      cancelled = true;
      timers.forEach(clearTimeout);
    };
  }, [token, savingKey, setData]);
}
