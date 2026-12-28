// Saved videos (Save on the Video Agent page, and the Saved videos page): how they are described, and how fresh
// answers from the API are put into a loaded list without reloading it.
import type * as api from "../api";
import { formatFileSize } from "./format";

export const PROGRESS_POLL_MS = 700; // how often a running save's progress is checked (the API answers from memory, at once)
export const LOOKUP_AGAIN_MS = 5000; // a save that stopped running is read again from the database at most this often
export const DONE_HOLD_MS = 1200; // a finished save shows 100% at least this long, then offers Preview and Post
export const LOW_QUALITY_BELOW = 720; // a saved copy under 720p offers Save again

// "4K", "1080p"
export function qualityLabel(resolution: number | null): string | null {
  if (!resolution) return null;
  return resolution >= 2160 ? "4K" : `${resolution}p`;
}

// "4K · 312 MB", "1080p · 8.1 MB"
export function savedDetails(saved: api.SavedVideo): string {
  return [qualityLabel(saved.resolution), saved.file_size !== null ? formatFileSize(saved.file_size) : null]
    .filter(Boolean)
    .join(" · ");
}

// A saved copy in a low resolution (such as one saved before ffmpeg was found), which Save again can replace.
// Approved by the Director and not posted yet: it can be scheduled (a reminder), or posted now.
export function isPostableStage(stage: api.VideoReviewStage | null | undefined): boolean {
  return stage === "ready_to_post" || stage === "scheduled";
}
export const isPostableVideo = (saved: { review_stage: api.VideoReviewStage } | null | undefined) =>
  isPostableStage(saved?.review_stage);

// Saved, and never sent or sent back with changes: it can be sent for approval, once it has a caption.
export const canSendForApproval = (saved: api.SavedVideo | null | undefined) =>
  saved?.status === "ready" && saved.review_stage === "draft";

// Scheduled, and its time has passed: it should be posted now.
export function isDueVideo(saved: { review_stage: api.VideoReviewStage; scheduled_for: string | null }, now = Date.now()) {
  return saved.review_stage === "scheduled" && saved.scheduled_for !== null && new Date(saved.scheduled_for).getTime() <= now;
}

// LinkedIn refused the app's last try. A video scheduled again for later is waiting for its next one instead.
export function couldNotPost(saved: api.SavedVideo): boolean {
  return saved.publish_attempt?.state === "Rejected" && (saved.review_stage === "ready_to_post" || isDueVideo(saved));
}

export function isLowQuality(saved: api.SavedVideo): boolean {
  return saved.status === "ready" && saved.resolution !== null && saved.resolution < LOW_QUALITY_BELOW;
}

type WithVideos = { items: api.VideoItem[] };

// Videos fresh from the server, shown in place without reloading the list.
export function withVideos<T extends WithVideos>(data: T | null, fresh: api.VideoItem[]): T | null {
  if (!data) return data;
  const byId = new Map(fresh.map((v) => [v.id, v]));
  return { ...data, items: data.items.map((v) => byId.get(v.id) ?? v) };
}

// Fresh progress of running saves (by saved video id), shown in place.
export function withProgress<T extends WithVideos>(
  data: T | null,
  progress: ReadonlyMap<number, api.SaveProgress>,
): T | null {
  if (!data || progress.size === 0) return data;
  return {
    ...data,
    items: data.items.map((v) => {
      const fresh = v.saved?.status === "saving" ? progress.get(v.saved.id) : undefined;
      return fresh && v.saved ? { ...v, saved: { ...v.saved, progress: fresh } } : v;
    }),
  };
}

// What a running save is doing, under its bar.
export function savingNote(progress: api.SaveProgress): string {
  switch (progress.stage) {
    case "waiting":
      return "Starts when another save finishes";
    case "preparing":
      return "Getting the video from YouTube";
    case "downloading": {
      const done = progress.downloaded_bytes ?? 0;
      const amount =
        progress.total_bytes !== null
          ? `${formatFileSize(done)} of ${formatFileSize(progress.total_bytes)}`
          : `${formatFileSize(done)} so far`;
      return [qualityLabel(progress.resolution), amount].filter(Boolean).join(" · ");
    }
    case "finishing":
      return "Finishing up";
    case "done":
      return "Saved";
  }
}

export const WAITING: api.SaveProgress = {
  stage: "waiting",
  percent: 0,
  downloaded_bytes: null,
  total_bytes: null,
  resolution: null,
};
export const STARTING: api.SaveProgress = { ...WAITING, stage: "preparing" };

// A finished save, at 100% until it offers Preview and Post.
export function doneProgress(saved: api.SavedVideo): api.SaveProgress {
  const { file_size, resolution } = saved;
  return { stage: "done", percent: 100, downloaded_bytes: file_size, total_bytes: file_size, resolution };
}

export function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}
