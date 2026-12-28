import { useState } from "react";
import * as api from "../api";
import { ApiError } from "../api";
import { notify } from "./notify";

// Starts saving a kept video. Save answers at once: the download runs in the background, and the list it is shown in
// follows its progress (useSaveProgress). `startingIds` are the videos whose Save request is on its way.
export function useStartSave(token: string | null, onUpdated: (fresh: api.VideoItem[]) => void) {
  const [startingIds, setStartingIds] = useState<ReadonlySet<number>>(new Set());

  async function saveVideo(video: api.VideoItem) {
    if (!token || startingIds.has(video.id)) return;
    setStartingIds((ids) => new Set(ids).add(video.id));
    try {
      const item = await api.saveVideo(token, video.id);
      onUpdated([item]);
      if (item.saved?.status === "saving") {
        notify.info({
          title: "Saving in the background",
          message: `“${video.title}” is downloading in its highest resolution. Keep working: you'll get a notification when it's ready.`,
        });
      }
    } catch (err) {
      notify.error({
        title: "Could not save the video",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setStartingIds((ids) => {
        const next = new Set(ids);
        next.delete(video.id);
        return next;
      });
    }
  }

  return { startingIds, saveVideo };
}
