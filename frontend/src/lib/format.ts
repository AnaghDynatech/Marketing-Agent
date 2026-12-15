// Date and time formatting for the whole app. Always India Standard Time,
// always through Intl with an explicit time zone (never a bare toLocaleString()).
//   formatDate("2026-12-03T05:12:00Z")      -> "3 Dec 2026"
//   formatDateTime("2026-12-03T05:12:00Z")  -> "3 Dec 2026, 10:42 IST"
//   formatTime(..., { seconds: true })      -> "10:42:05 IST"
//   formatRelative(...)                     -> "22m ago" (show formatDateTime in a tooltip)

export const APP_TIME_ZONE = "Asia/Kolkata";

export type DateInput = string | number | Date | null | undefined;

const dateFormat = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: APP_TIME_ZONE,
});

const timeFormat = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: APP_TIME_ZONE,
});

const timeWithSecondsFormat = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
  timeZone: APP_TIME_ZONE,
});

// The backend stores UTC; a timestamp that arrives without an offset
// ("2026-12-03T05:12:00") is read as UTC rather than as browser-local time.
const NAIVE_DATETIME = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/;

export function toDate(value: DateInput): Date | null {
  if (value === null || value === undefined || value === "") return null;
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value;
  const input = typeof value === "string" && NAIVE_DATETIME.test(value) ? `${value.replace(" ", "T")}Z` : value;
  const date = new Date(input);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** "3 Dec 2026", or the fallback when there is no valid date. */
export function formatDate(value: DateInput, fallback = "—"): string {
  const date = toDate(value);
  return date ? dateFormat.format(date) : fallback;
}

/** "10:42 IST" (or "10:42:05 IST" with seconds). */
export function formatTime(value: DateInput, options: { seconds?: boolean } = {}, fallback = "—"): string {
  const date = toDate(value);
  if (!date) return fallback;
  return `${(options.seconds ? timeWithSecondsFormat : timeFormat).format(date)} IST`;
}

/** "3 Dec 2026, 10:42 IST". */
export function formatDateTime(value: DateInput, fallback = "—"): string {
  const date = toDate(value);
  if (!date) return fallback;
  return `${dateFormat.format(date)}, ${timeFormat.format(date)} IST`;
}

/** A video's length as the player shows it: 95 -> "1:35", 3607 -> "1:00:07". */
export function formatDuration(seconds: number | null | undefined, fallback = "—"): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) return fallback;
  const s = Math.round(seconds);
  const hours = Math.floor(s / 3600);
  const minutes = Math.floor((s % 3600) / 60);
  const rest = String(s % 60).padStart(2, "0");
  return hours > 0 ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}` : `${minutes}:${rest}`;
}

const sizeFormat = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 1 });

/** A file's size: 8128323 -> "8.1 MB", 820000 -> "820 KB". */
export function formatFileSize(bytes: number | null | undefined, fallback = "—"): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return fallback;
  if (bytes >= 1e9) return `${sizeFormat.format(bytes / 1e9)} GB`;
  if (bytes >= 1e6) return `${sizeFormat.format(bytes / 1e6)} MB`;
  return `${sizeFormat.format(Math.max(1, Math.round(bytes / 1e3)))} KB`;
}

/** "just now", "22m ago", "3h ago", "2d ago"; older than a week falls back to the date. */
export function formatRelative(value: DateInput, now: number = Date.now(), fallback = "—"): string {
  const date = toDate(value);
  if (!date) return fallback;
  const seconds = Math.round((now - date.getTime()) / 1000);
  if (seconds < 45) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  if (days <= 7) return `${days}d ago`;
  return dateFormat.format(date);
}
