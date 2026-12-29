// Thin wrapper around the backend's FastAPI endpoints - one place that knows
// the base URL, auth header, and response shapes, so pages/components don't
// have to. Lists and posts are also kept in the browser (lib/cache.ts); the
// peek… functions give a page its kept copy to show while it asks again.
import { cachedRead, change, peek, type Copy } from "./lib/cache";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

export class ApiError extends Error {
  status: number;
  /** The server's own sentence, kept even when `message` is replaced by a shared one (a 403 says "no permission"). */
  detail: string | null;
  constructor(status: number, message: string, detail: string | null = null) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

// Plain-sentence messages for the cases every screen shares.
export const NETWORK_ERROR_MESSAGE = "Can't reach the server. Check your connection and try again.";
export const FORBIDDEN_MESSAGE = "You don't have permission to do this.";
export const SESSION_EXPIRED_MESSAGE = "Your session expired. Sign in again.";

// The two sign-in calls: their 401 and 403 keep the server's own sentence
// ("Invalid email or password.", "Use your Dynatech Microsoft account.").
const SIGN_IN_PATHS = new Set(["/auth/login", "/auth/microsoft"]);

// Called when any request except sign-in comes back 401. AuthProvider
// registers this to clear the token (which sends the user to /login).
let unauthorizedHandler: (() => void) | null = null;
export function setUnauthorizedHandler(handler: (() => void) | null) {
  unauthorizedHandler = handler;
}

// "image_text" -> "Image text"
function fieldLabel(loc: unknown): string | null {
  if (!Array.isArray(loc)) return null;
  const field = [...loc].reverse().find((part) => typeof part === "string" && !["body", "query", "path"].includes(part));
  if (typeof field !== "string") return null;
  const words = field.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

// FastAPI `detail` -> plain text: a string as is (no JSON quotes); a 422
// list as one line per problem ("Caption: field required").
function detailToMessage(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const lines = detail.map((item) => {
      if (item && typeof item === "object" && "msg" in item) {
        const msg = String((item as { msg: unknown }).msg);
        const field = fieldLabel((item as { loc?: unknown }).loc);
        return field ? `${field}: ${msg.charAt(0).toLowerCase()}${msg.slice(1)}` : msg;
      }
      return typeof item === "string" ? item : JSON.stringify(item);
    });
    return lines.length ? lines.join("\n") : null;
  }
  if (detail && typeof detail === "object") {
    const message = (detail as { message?: unknown }).message;
    return typeof message === "string" ? message : JSON.stringify(detail);
  }
  return null;
}

function request<T>(path: string, options: RequestInit = {}, token?: string | null): Promise<T> {
  const ask = () => send<T>(path, options, token);
  return (options.method ?? "GET") === "GET" ? cachedRead(path, ask) : change(path, ask);
}

// "?a=1&b=2" for the filters that are set.
function query(filters: object): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  return `?${params}`;
}

async function send<T>(path: string, options: RequestInit, token?: string | null): Promise<T> {
  const headers: Record<string, string> = {
    ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) headers["Authorization"] = `Bearer ${token}`;

  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, { ...options, headers });
  } catch {
    // Network failure, server down, or the request was cut off (e.g. by
    // navigating away). Status 0: never treated as a sign-out.
    throw new ApiError(0, NETWORK_ERROR_MESSAGE);
  }
  if (!res.ok) {
    let detail: unknown = undefined;
    try {
      const body = await res.json();
      detail = body?.detail;
    } catch {
      // response wasn't JSON - fall back to statusText
    }
    const serverMessage = detailToMessage(detail);
    let message = serverMessage ?? (res.statusText || `Request failed (${res.status}).`);
    const signIn = SIGN_IN_PATHS.has(path);
    if (res.status === 403 && !signIn) message = FORBIDDEN_MESSAGE;
    if (res.status === 401 && !signIn) {
      message = SESSION_EXPIRED_MESSAGE;
      unauthorizedHandler?.();
    }
    throw new ApiError(res.status, message, serverMessage);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

// ---------------------------------------------------------------------------
// Types - mirror the backend's dataclasses/response shapes
// ---------------------------------------------------------------------------

export interface User {
  id: number;
  email: string;
  name: string;
  role: string;
}

export interface LoginResponse {
  token: string;
  user: User;
}

/** One article a researched topic is built from. */
export interface TopicSourceItem {
  source: string;
  title: string;
  url: string;
  published: string | null;
  /** The main article: its link is the topic's source_link, the page the Content Agent reads. */
  is_primary: boolean;
}

/** Where one sentence of a researched topic's caption or short brief is taken from. */
export interface TopicCitation {
  part: "caption" | "brief";
  sentence: string;
  /**
   * sourced: the words in `support` were found in those sources; own_words: the agent wrote the sentence itself to
   * introduce the topic; unconfirmed: the words the agent named were not found in its sources.
   */
  status: "sourced" | "own_words" | "unconfirmed";
  /** The source (by its link, one of the topic's sources) and the exact words taken from it. */
  support: { url: string; quote: string }[];
}

export interface Topic {
  rank: number | null;
  topic_name: string;
  caption: string;
  short_brief: string;
  source_type: string;
  source_link: string;
  score: number;
  industry: string;
  is_own_topic: boolean;
  author_name: string | null;
  // Every article the topic is built from, its Dynatech product pillar, and whether it is borderline (Marketing
  // rules). Returned with the run; empty for topics added by hand and for topics of the earlier, removed version.
  sources?: TopicSourceItem[];
  /** Which line is taken from where; empty for topics made before 14 Dec 2026 and for topics added by hand. */
  citations?: TopicCitation[];
  pillar?: string | null;
  needs_review?: boolean;
  review_reason?: string | null;
}

export interface SkippedSource {
  url: string;
  category: string;
  source_type: string;
  reason: string;
}

export interface ResearchRunResult {
  industry: string;
  ist_date: string;
  status: "ok" | "partial" | "failed" | "in_progress";
  topics: Topic[];
  candidate_count: number;
  skipped_sources: SkippedSource[];
  warnings: string[];
  from_cache: boolean;
  used_web_search: boolean;
  topics_per_run: number;
  generated_at_utc: string;
  /** Fetched articles the Marketing rules (or a YouTube link) kept away from the model. */
  excluded_items?: { title: string; url: string; source: string; reason: string }[];
  /** Topics the scope judge left out as outside Dynatech's scope. */
  judged_out?: LeftOutItem[];
  /** Topics left out because a topic already made (last 15 days, newest 30) covers the same announcement. */
  repeats?: LeftOutItem[];
  /** The step-by-step process log of the run that returned this result (every run writes one). */
  log_file?: string | null;
}

export interface TopicListItem {
  id: number;
  research_run_id: number | null;
  industry: string;
  ist_date: string | null;
  rank: number | null;
  topic_name: string;
  caption: string;
  short_brief: string;
  source_type: string;
  source_link: string;
  score: number;
  is_own_topic: boolean;
  author_name: string | null;
  created_at: string | null;
}

export interface TopicListResponse {
  total: number;
  items: TopicListItem[];
}

export interface TopicListFilters {
  industry?: string;
  source_type?: string;
  is_own_topic?: boolean;
  min_score?: number;
  date_from?: string;
  date_to?: string;
  search?: string;
  limit?: number;
  offset?: number;
}

export interface OwnTopic {
  id: number;
  topic_name: string;
  caption: string;
  short_brief: string;
  source_type: string;
  source_link: string;
  is_own_topic: boolean;
  author_name: string | null;
  created_at: string | null;
}

/** One link the Research Agent reads: what the Sources table shows. */
export interface Source {
  id: number;
  source_type: string;
  category: string;
  url: string;
  created_at: string | null;
}

/** What importing a file did: links found, new ones added, ones already in the list, and the categories the file had. */
export interface SourceImportResult {
  found: number;
  added: number;
  skipped: number;
  categories: string[];
  warnings: string[];
}

export interface GraphicBox {
  title: string;
  detail: string;
}

export interface GraphicSlide {
  title: string;
  body: string;
}

export interface GraphicSection {
  title: string;
  body: string;
  /** A one-pager's items, each "Title: one line". */
  bullets: string[];
  /** Section 1 of a one-pager: each item's icon (a Tabler icon name, "" for none), in item order. */
  icons?: string[];
}

export interface Graphic {
  /** A one-pager's Title. */
  headline?: string;
  /** A one-pager's Subtitle. */
  subheadline?: string;
  /** A one-pager's Introduction (Marketing's guidelines, 21 Dec 2026); older versions have none. */
  intro?: string;
  boxes?: GraphicBox[];
  bottom_line?: string;
  slides?: GraphicSlide[];
  sections?: GraphicSection[];
  details?: string[];
  cta_line?: string;
  contact?: string;
}

export interface VisualDirection {
  eye_catcher_needed: boolean;
  eye_catcher_text: string;
  primary_visual: string;
  avoid: string[];
}

export interface ContentVersion {
  version_number: number;
  caption: string;
  hashtags: string[];
  image_text: string;
  post_description: string;
  facts_used: string[];
  unsupported_snippets: string[];
  grounding_warning: boolean;
  validation_warnings: string[];
  image_brief: string | null;
  image_url: string | null;
  // Non-null only for images generated after the layers feature shipped,
  // and not produced by the AI-brush (inpaint) tool, which re-flattens
  // everything - this is what gates the canvas's Layers tab.
  background_image_link: string | null;
  image_layers: ImageLayer[];
  is_chosen: boolean;
  is_approved: boolean;
  /** Where this version is: each version is reviewed on its own (Drafting, Awaiting approval, Marketing approval,
   * Director approval, or the post's Ready to post / Scheduled / Posted once approved). */
  status: string;
  /** The stage of its open review, or null. */
  review_stage: "marketing" | "director" | null;
  // True while this exact version is in review (Marketing or Director) -
  // see submitForReview/listApprovalRequests below.
  pending_approval: boolean;
  /** While it is back in Drafting because a reviewer sent it back: who, when and why. */
  changes_requested: VersionSentBack | null;
  layout: string | null;
  /** The content angle (a notebook note's title) its page was written in; null when it was written without one. */
  angle?: string | null;
  graphic: Graphic;
  missing_info: string[];
  visual_direction: VisualDirection;
  source_page_used: boolean;
  source_status: string | null;
  /** The numbered sources this version's lines can be taken from (the topic's articles, main first). */
  sources?: VersionSource[];
  /**
   * Where each sentence of the caption and each line of the text on the image is taken from. Empty for versions made
   * before 15 Dec 2026, for a topic with no source, and for a hand edit of a version that had none.
   */
  citations?: VersionCitation[];
}

/** One numbered source a post version's lines can be taken from. */
export interface VersionSource {
  source: string;
  title: string;
  /** Null for the text typed by the person who added the topic by hand. */
  url: string | null;
  published: string | null;
  is_primary: boolean;
  /** False when its page could not be read: only its title and the lines the topic quoted from it were known. */
  read: boolean;
}

/** Where one line of a version's caption or of the text on its image is taken from. */
export interface VersionCitation {
  part: "caption" | "graphic";
  /** "Caption", or where it sits on the image: "Headline", "Box 2", "Slide 3 title", ... */
  label: string;
  text: string;
  /**
   * sourced: the words in `support` were found in those sources; own_words: the agent's own wording, taking no fact
   * from a source; unconfirmed: the words the agent named were not found; edited: a person wrote or changed it.
   */
  status: "sourced" | "own_words" | "unconfirmed" | "edited";
  /** The source (its number in `sources`, 1 = the first) and the exact words taken from it. */
  support: { source: number; quote: string }[];
}

export interface VersionSentBack {
  stage: "marketing" | "director";
  reviewed_by: string | null;
  reviewed_at: string | null;
  comment: string | null;
}

export interface ImageLayer {
  id: string;
  type: "text" | "logo" | "asset" | "panel" | "shape" | "icon";
  x: number;
  y: number;
  width: number;
  height: number;
  text?: string | null;
  asset_link?: string | null;
  /** "panel" and "shape": which corners are rounded ("tl", "tr", "br", "bl"). */
  corners?: string[] | null;
  /** A styled text layer's style (server: visual_agent/styled_text.py). "lead_in" to "website" are the one-pager
   * page's (21 Dec 2026); "intro", "heading", "bullets", "body" and "cta" are only on images made on 18 Dec 2026
   * with the full one-pager page. */
  style?:
    | "title"
    | "sub"
    | "points"
    | "button"
    | "note"
    | "label"
    | "lead_in"
    | "pill"
    | "item"
    | "section"
    | "benefit"
    | "step"
    | "footer"
    | "website"
    | "intro"
    | "heading"
    | "bullets"
    | "body"
    | "cta"
    | null;
  /** A styled text layer's size, as a share of the image height. */
  size?: number | null;
  /** A text or shape colour, such as "#263367" - set by the server, never chosen in the UI. */
  color?: string | null;
  /** A text's second colour (the headline's first part, the key points' markers) - set by the server. */
  accent?: string | null;
  /** A panel's or shape's corner radius, as a share of the image's shorter side. */
  radius?: number | null;
  /** A panel's or shape's name in the Layers list ("Text panel", "Button") - set by the server. */
  name?: string | null;
  /** On the text panel: the image's design (server: visual_agent/post_design.py), such as "left-indigo-tab". */
  design?: string | null;
  /** On a glass panel: false draws it without its drop shadow (the text panel beside a post's picture). */
  shadow?: boolean | null;
  /** A text's phrases drawn in its accent colour (the product a one-pager's Title names) - set by the server. */
  highlight?: string[] | null;
  /** A shape's second colour: it fades diagonally from `color` (top left) to this (bottom right). */
  color_to?: string | null;
  /** A shape's thin outline along its inside edge, such as "#D1E2F1". */
  outline?: string | null;
  /** "right": the shape's right side comes to a point (the one-pager's "Next Step" block). */
  point?: "right" | null;
  /** An icon layer's icon (a Tabler icon name, shown in the Layers list). */
  icon?: string | null;
  /** An icon layer's SVG paths on a 24 x 24 grid, drawn as 2-unit lines with round ends. */
  paths?: string[] | null;
}

export interface ContentConfig {
  fold_desktop_chars: number;
  fold_mobile_chars: number;
  max_caption_chars: number;
  min_versions_per_post: number;
  max_versions_per_post: number;
  /** How many versions Generate writes when nobody says (1 unless the server is set otherwise). */
  default_versions_per_post?: number;
  layouts: string[]; // the layouts offered today (one-pagers only, Dec 2026)
  default_layout?: string;
  layout_labels: Record<string, string>;
}

export interface ContentPostSummary {
  id: number;
  /** Who created the post. */
  owner_id: number | null;
  topic_id: number | null;
  topic_name: string | null;
  status: string;
  /** A reviewer sent it back with comments and it is waiting in Drafting for the creator to fix. */
  changes_requested: boolean;
  created_at: string | null;
  /** It is on LinkedIn (Posted): only a Marketing Head, Director or Admin can delete it. */
  on_linkedin: boolean;
  /** Deleting it deletes it on LinkedIn too (the app knows its ID); otherwise it was posted by hand. */
  removable_on_linkedin: boolean;
  platforms: {
    platform: string;
    status: string;
    /** Versions requested or in review (Awaiting / Marketing / Director approval): each is its own board card. */
    review_versions: { version_number: number; status: string }[];
  }[];
}

/** One review step: Marketing's or the Director's, with the reviewer's comment if they sent it back. */
export interface ReviewEntry {
  id: number;
  stage: "marketing" | "director";
  status: "pending" | "approved" | "rejected";
  version_number: number;
  requested_by: string | null;
  requested_at: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  comment: string | null;
}

export interface ContentPlatformDetail {
  platform: string;
  status: string;
  changes_requested: boolean;
  /** "marketing" or "director" while a review is open (the first one, when several versions are in review), else null. */
  pending_stage: "marketing" | "director" | null;
  /** The version the Director approved, if any. For now a post has at most one. */
  approved_version: number | null;
  scheduled_for: string | null;
  scheduled_by: string | null;
  posted_at: string | null;
  posted_by: string | null;
  post_url: string | null;
  reviews: ReviewEntry[];
  versions: ContentVersion[];
}

export interface ContentPostDetail {
  id: number;
  owner_id: number | null;
  topic_id: number | null;
  topic_name: string | null;
  topic_caption: string | null;
  status: string;
  created_at: string | null;
  platforms: ContentPlatformDetail[];
}

export interface SelectedContentItem {
  id: number;
  post_id: number;
  topic_id: number | null;
  topic_name: string | null;
  platform: string | null;
  version_number: number;
  caption: string;
  hashtags: string[];
  image_text: string;
  image_brief: string | null;
  image_url: string | null;
  chosen_by: string | null;
  chosen_at: string | null;
  /** Ready to post | Scheduled | Posted */
  status: string;
  scheduled_for: string | null;
  /** Who set the schedule. */
  scheduled_by: string | null;
  /** At its scheduled time the app publishes it by itself (LinkedIn is set up); otherwise the time brings a
   * reminder. */
  auto_publish: boolean;
  posted_at: string | null;
  post_url: string | null;
  /** Posted, and Remove from LinkedIn deletes it there too (the app knows its ID). False: it was posted by hand, so
   * Remove only moves it back to Ready to post. */
  removable_on_linkedin: boolean;
  /** The app's latest try at publishing it on LinkedIn; null when it was never tried. */
  publish_attempt: PublishAttempt | null;
}

/** Sending: being published now. Rejected: LinkedIn refused, nothing posted. Unknown: it may be on LinkedIn, so a
 * person checks before it is tried again. */
export interface PublishAttempt {
  state: "Sending" | "Posted" | "Rejected" | "Unknown";
  at: string | null;
}

export interface GenerateContentResultItem {
  topic_id: number;
  ok: boolean;
  post_id?: number;
  platform?: string;
  versions?: ContentVersion[];
  error?: string;
}

// ---------------------------------------------------------------------------
// Calls
// ---------------------------------------------------------------------------

export function login(email: string, password: string): Promise<LoginResponse> {
  return request<LoginResponse>("/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

/** Swap Microsoft's ID token (from MSAL) for the app's own sign-in token. */
export function loginWithMicrosoft(idToken: string): Promise<LoginResponse> {
  return request<LoginResponse>("/auth/microsoft", {
    method: "POST",
    body: JSON.stringify({ id_token: idToken }),
  });
}

export function getCurrentUser(token: string): Promise<User> {
  return request<User>("/auth/me", {}, token);
}

export function triggerResearch(
  token: string,
  industry: string,
  topicsPerRun: number,
  refresh: boolean,
): Promise<ResearchRunResult> {
  const params = new URLSearchParams({
    industry,
    refresh: String(refresh),
    topics_per_run: String(topicsPerRun),
  });
  return request<ResearchRunResult>(`/research/run?${params}`, { method: "POST" }, token);
}

export function getTodaysTopics(industry: string, topicsPerRun?: number): Promise<ResearchRunResult> {
  return request<ResearchRunResult>(`/research/topics${query({ industry, topics_per_run: topicsPerRun })}`);
}

export function peekTodaysTopics(industry: string): Copy<ResearchRunResult> | null {
  return peek(`/research/topics${query({ industry })}`);
}

/** Where a topic came from: every article of a researched topic, or the one link of the others, and its citations. */
export interface TopicSources {
  topic_id: number;
  sources: TopicSourceItem[];
  citations?: TopicCitation[];
}

export function getTopicSources(topicId: number): Promise<TopicSources> {
  return request<TopicSources>(`/topics/${topicId}/sources`);
}

export function peekTopicSources(topicId: number): Copy<TopicSources> | null {
  return peek(`/topics/${topicId}/sources`);
}

// ---- Video Agent: regular YouTube videos (never Shorts), 3 minutes or shorter, inside Dynatech's scope (never topics) ----

export const DEFAULT_VIDEOS_PER_RUN = 3;
export const MAX_VIDEOS_PER_RUN = 10;

/** A video the Video Agent kept. */
export interface VideoItem {
  id: number;
  video_id: string;
  title: string;
  /** YouTube's own description of the video. */
  description: string | null;
  duration_seconds: number;
  channel: string;
  url: string;
  /** Upload date. */
  published_at: string | null;
  /** The MP4 downloaded with Save; null until someone saves the video. Not sent with a run's result. */
  saved?: SavedVideo | null;
}

/** A kept video's MP4 in the app's file storage (highest resolution), saved to preview and post on LinkedIn. */
export interface SavedVideo {
  id: number;
  /** saving: downloading in the background; failed: see `error`, Save tries again. */
  status: "saving" | "ready" | "failed";
  /** While saving: how far it has got (getSaveProgress has it fresh); null otherwise. */
  progress: SaveProgress | null;
  /** A still from the video (JPEG) once saved; pass it through apiUrl(). Works in an <img> without the sign-in. */
  poster_url: string | null;
  /** Why the last download failed, in plain words. */
  error: string | null;
  /** Bytes, once saved. */
  file_size: number | null;
  /** 2160 for 4K (the shorter side); null when unknown. */
  resolution: number | null;
  saved_at: string | null;
  saved_by: string | null;
  /** Set once it is on LinkedIn: the app posted it, or someone posted it by hand and confirmed it here. */
  posted_at: string | null;
  posted_by: string | null;
  post_url: string | null;
  /** While it is scheduled (stage scheduled): when to post it, and who set that. */
  scheduled_for: string | null;
  scheduled_by: string | null;
  /** Scheduled, and the app posts it on LinkedIn by itself at that time (LinkedIn is set up); otherwise a reminder. */
  auto_publish: boolean;
  /** The app's latest try at posting it on LinkedIn; null when it never tried. */
  publish_attempt: VideoPublishAttempt | null;
  /** Posted, and Remove from LinkedIn can delete it there too (the app knows its ID); otherwise it was posted by hand
   * and only moves back to Ready to post. */
  removable_on_linkedin: boolean;
  /** Where its LinkedIn caption's review is (Marketing, then the Director); it can be scheduled or posted once
   * ready_to_post (or scheduled). */
  review_stage: VideoReviewStage;
  /** Back in draft because a reviewer asked for changes (their comment is in getVideoReview). */
  changes_requested: boolean;
}

/** The app's try at posting a saved video on LinkedIn. Sending: uploading in the background (step says how far: the
 * upload, LinkedIn processing it, creating the post). Posted. Rejected: LinkedIn refused, nothing was posted (message
 * says why). Unknown: LinkedIn didn't confirm the post, so it may be there: check before trying again. */
export interface VideoPublishAttempt {
  state: "Sending" | "Posted" | "Rejected" | "Unknown";
  step: "upload" | "processing" | "post" | null;
  message: string | null;
  at: string | null;
}

/** draft: never sent for approval, or sent back; ready_to_post: the Director approved the caption; scheduled: approved,
 * with a time to post it. */
export type VideoReviewStage =
  | "draft"
  | "marketing_review"
  | "director_review"
  | "ready_to_post"
  | "scheduled"
  | "posted";

/** How far a background save has got. */
export interface SaveProgress {
  /** waiting: for a free download slot (two run at a time); preparing: reading the video on YouTube; downloading;
   * finishing: joining video and sound, then recording the saved video; done: recorded, the row says ready. */
  stage: "waiting" | "preparing" | "downloading" | "finishing" | "done";
  /** Of the whole save, 0-100 (100 when done). Never goes down. */
  percent: number;
  downloaded_bytes: number | null;
  /** null when YouTube doesn't state the size. */
  total_bytes: number | null;
  /** Known once the video is read: 1080 for 1080p, 2160 for 4K. */
  resolution: number | null;
}

export interface VideoListResponse {
  total: number;
  items: VideoItem[];
}

export interface VideoListFilters {
  industry?: string;
  search?: string;
  /** "saved": saved videos, posted or not; "posted": the ones posted on LinkedIn. */
  state?: "saved" | "posted";
  limit?: number;
  offset?: number;
}

/** Something an agent looked at and left out, with the reason (scope judge, length or title check). */
export interface LeftOutItem {
  title: string;
  url: string;
  reason: string;
}

export interface VideoRunResult {
  industry: string;
  status: "ok" | "no_new" | "no_match" | "failed" | "in_progress";
  requested: number;
  message: string;
  /** Kept by this run. */
  videos: VideoItem[];
  /** Uploads from the YouTube channels never checked before. */
  new_count: number;
  /** Of those, looked at by this run. */
  checked_count: number;
  left_out: LeftOutItem[];
  skipped_sources: { url: string; category: string; reason: string }[];
  warnings: string[];
  /** Where this run's step-by-step process log was saved (every run writes one). */
  log_file?: string | null;
  /** YouTube Data API calls of this run (1 quota unit each). */
  youtube_api_calls?: number;
}

export function listVideos(token: string, filters: VideoListFilters): Promise<VideoListResponse> {
  return request<VideoListResponse>(`/videos${query(filters)}`, {}, token);
}

export function peekVideos(filters: VideoListFilters): Copy<VideoListResponse> | null {
  return peek(`/videos${query(filters)}`);
}

export function runVideoAgent(token: string, industry: string, count: number): Promise<VideoRunResult> {
  const params = new URLSearchParams({ industry, count: String(count) });
  return request<VideoRunResult>(`/videos/run?${params}`, { method: "POST" }, token);
}

/** Starts downloading the kept video in its highest resolution, in the background; answers at once (status saving). */
export function saveVideo(token: string, videoId: number): Promise<VideoItem> {
  return request<VideoItem>(`/videos/${videoId}/save`, { method: "POST" }, token);
}

/** These kept videos (or saved videos, by saved video id) as the list shows them: asked once a save stops running,
 * to show how it ended, and to open a saved video named in a notification's link. */
export function lookupVideos(token: string, videoIds: number[], savedIds: number[] = []): Promise<VideoListResponse> {
  const params = new URLSearchParams([
    ...videoIds.map((id) => ["ids", String(id)]),
    ...savedIds.map((id) => ["saved_ids", String(id)]),
  ]);
  return request<VideoListResponse>(`/videos/lookup?${params}`, {}, token);
}

export interface SaveProgressItem {
  /** The saved video's id. */
  id: number;
  /** false: no save of it runs any more; lookupVideos tells how it ended. */
  running: boolean;
  /** Stage done (100%) for a save that just finished; null for one that failed. */
  progress: SaveProgress | null;
}

/** How far these saves have got (saved video ids). Answers at once (the API doesn't read the database for it), so the
 * page asks about every second while a save runs. */
export function getSaveProgress(token: string, savedIds: number[]): Promise<{ items: SaveProgressItem[] }> {
  const params = new URLSearchParams(savedIds.map((id) => ["ids", String(id)]));
  return request<{ items: SaveProgressItem[] }>(`/videos/saved/progress?${params}`, {}, token);
}

/** Links that play and download a saved video for the next hour; pass them through apiUrl(). */
export interface SavedVideoLinks {
  preview_url: string;
  download_url: string;
  expires_in_seconds: number;
}

export function getSavedVideoLinks(token: string, savedId: number): Promise<SavedVideoLinks> {
  return request<SavedVideoLinks>(`/videos/saved/${savedId}/links`, {}, token);
}

/** A path on the API (such as a saved video's link) as a full URL. */
export function apiUrl(path: string): string {
  return `${API_BASE_URL}${path}`;
}

/** A saved video on the Saved videos page: its file saving or failed, else where its caption's review is (in_review:
 * with Marketing or the Director). */
export type SavedVideoState = "draft" | "in_review" | "ready_to_post" | "scheduled" | "posted" | "saving" | "failed";

/** The Saved videos page: kept videos that were saved (each with `saved`), newest save first. */
export interface SavedVideoListResponse extends VideoListResponse {
  /** Every saved video, whatever the filters: how many in each state, and the space the saved files take. */
  summary: { count: number; total_bytes: number } & Record<SavedVideoState, number>;
}

export interface SavedVideoFilters {
  state?: SavedVideoState;
  search?: string;
  limit?: number;
  offset?: number;
}

export function listSavedVideos(token: string, filters: SavedVideoFilters): Promise<SavedVideoListResponse> {
  return request<SavedVideoListResponse>(`/videos/saved${query(filters)}`, {}, token);
}

export function peekSavedVideos(filters: SavedVideoFilters): Copy<SavedVideoListResponse> | null {
  return peek(`/videos/saved${query(filters)}`);
}

/** What deleting saved videos did: the ids deleted, the bytes freed, and the ones kept with the reason (on LinkedIn and
 * the person isn't a Marketing Head, Director or Admin; LinkedIn didn't delete it there; being posted right now). */
export interface DeletedSavedVideos {
  deleted: number[];
  freed_bytes: number;
  skipped: { id: number; reason: string }[];
}

/** Deletes saved videos (saved video ids): their MP4s and records. One still saving stops downloading; one on
 * LinkedIn is deleted there first (Marketing Head, Director, Admin only). The videos stay in the Video Agent's list,
 * where Save downloads them again. Ids that don't exist any more are left out. */
export function deleteSavedVideos(token: string, savedIds: number[]): Promise<DeletedSavedVideos> {
  return request<DeletedSavedVideos>(
    "/videos/saved/delete",
    { method: "POST", body: JSON.stringify({ ids: savedIds }) },
    token,
  );
}

/** Downloads a saved (or failed) video again in the highest resolution YouTube has, in the background, replacing the
 * saved copy; answers at once (status saving). It stays marked as posted. */
export function saveVideoAgain(token: string, savedId: number): Promise<VideoItem> {
  return request<VideoItem>(`/videos/saved/${savedId}/save-again`, { method: "POST" }, token);
}

/** Sets or changes the time to post the saved video (typed in IST, "2026-12-10 09:30"), once the Director approved
 * its caption. Whoever scheduled and saved it get a reminder then; a person posts it. */
export function scheduleVideo(token: string, savedId: number, scheduledAtIst: string): Promise<VideoItem> {
  return request<VideoItem>(
    `/videos/saved/${savedId}/schedule`,
    { method: "POST", body: JSON.stringify({ scheduled_at_ist: scheduledAtIst }) },
    token,
  );
}

/** Removes the time to post: the video stays approved and is ready to post again. */
export function unscheduleVideo(token: string, savedId: number): Promise<VideoItem> {
  return request<VideoItem>(`/videos/saved/${savedId}/unschedule`, { method: "POST" }, token);
}

/** A video on the Approved page: the video as the lists show it, with what the Director approved. */
export interface ApprovedVideo extends VideoItem {
  saved: SavedVideo;
  approval: {
    review_id: number;
    /** The caption exactly as approved, hashtags included. */
    caption: string;
    sent_by: string | null;
    approved_by: string | null;
    approved_at: string | null;
  };
}

/** Saved videos the Director approved (ready to post, scheduled or posted), newest approval first. */
export function listApprovedVideos(token: string, industry: string): Promise<ApprovedVideo[]> {
  return request<ApprovedVideo[]>(`/videos/approved${query({ industry })}`, {}, token);
}

export function peekApprovedVideos(industry: string): Copy<ApprovedVideo[]> | null {
  return peek(`/videos/approved${query({ industry })}`);
}

/** How the app's latest try at posting a saved video on LinkedIn is going, and the video as the lists show it. */
export interface VideoPublishState {
  attempt: VideoPublishAttempt | null;
  video: VideoItem;
}

/** Start posting the saved video on LinkedIn now, with its approved caption (anyone signed in). Answers at once with the
 * try Sending: the upload runs in the background (minutes); check back with getVideoPublishState. 409 when it can't
 * start; `confirmNotPosted` after an unconfirmed try, once someone checked LinkedIn and it isn't there. */
export function publishVideo(token: string, savedId: number, confirmNotPosted = false): Promise<VideoPublishState> {
  return request<VideoPublishState>(
    `/videos/saved/${savedId}/publish`,
    { method: "POST", body: JSON.stringify({ confirm_not_posted: confirmNotPosted }) },
    token,
  );
}

export function getVideoPublishState(token: string, savedId: number): Promise<VideoPublishState> {
  return request<VideoPublishState>(`/videos/saved/${savedId}/publish`, {}, token);
}

/** Take a posted video off LinkedIn; it goes back to Ready to post (Marketing Head, Director, Admin). `appOnly` for a
 * video someone posted by hand: only move it back. 409 when it can't, 502 with LinkedIn's reason; nothing changes then. */
export function removeVideoFromLinkedIn(
  token: string,
  savedId: number,
  appOnly = false,
): Promise<Removal & { video: VideoItem }> {
  return request<Removal & { video: VideoItem }>(
    `/videos/saved/${savedId}/remove-from-linkedin`,
    { method: "POST", body: JSON.stringify({ app_only: appOnly }) },
    token,
  );
}

/** Someone posted the saved video on LinkedIn by hand, with its approved caption, and confirms it here, optionally with
 * the link to the post. Only once the Director approved it (scheduled or not). */
export function markVideoPosted(token: string, savedId: number, postUrl?: string): Promise<VideoItem> {
  return request<VideoItem>(
    `/videos/saved/${savedId}/mark-posted`,
    { method: "POST", body: JSON.stringify({ post_url: postUrl ?? null }) },
    token,
  );
}

/** Words of a video's caption that aren't from the video (the person gave them, or a number, link or DynaTech's name
 * that the transcript, title and description don't have), exactly as they stand in the caption, and why. */
export type NotInVideo = { text: string; why: string };

// The LinkedIn caption for a saved video, written by AI from the video's transcript (stored when it was saved).
export type VideoCaption = {
  caption: string;
  hashtags: string[]; // with the #
  text: string; // the caption, then the hashtags on their own line: what goes in the post
  from: "transcript" | "no_transcript" | "transcript_unreadable" | "edited"; // edited: a person's own edit
  note: string; // where the caption came from, as one sentence
  previous: string | null; // the text it replaced, for Undo
  could_not: string | null; // the part of the person's request AI left out, and why
  not_in_video: NotInVideo[];
  written_at: string | null;
  written_by: string | null;
  fresh: boolean; // written just now (the Preview types it out), not one kept from before
};

/** The caption written before, or (none yet, or rewrite) a new one; a new one takes the model's time (seconds).
 * `ask`: what the person wants, in their words, and the caption as they see it now: AI changes it to fit (or writes a
 * new one that does), from what the video says; what they add themselves is in not_in_video. Refused (409) while the caption is in review, approved or posted. */
export function getVideoCaption(
  token: string,
  savedId: number,
  rewrite = false,
  ask: { request?: string; current?: string } = {},
): Promise<VideoCaption> {
  return request<VideoCaption>(
    `/videos/saved/${savedId}/caption${rewrite ? "?rewrite=true" : ""}`,
    { method: "POST", body: JSON.stringify(ask) },
    token,
  );
}

/** Keeps the caption as the person edited it (it isn't sent for approval). */
export function saveVideoCaption(token: string, savedId: number, text: string): Promise<VideoCaption> {
  return request<VideoCaption>(`/videos/saved/${savedId}/caption`, { method: "PUT", body: JSON.stringify({ text }) }, token);
}

// ---- Saved videos' review: the LinkedIn caption goes to Marketing, then the Director, before the video is posted ----

export type ReviewStage = "marketing" | "director";

/** One review step of a saved video, as kept in its history. */
export interface VideoReviewStep {
  id: number;
  stage: ReviewStage;
  status: "pending" | "approved" | "rejected";
  requested_by: string | null;
  requested_at: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_note: string | null;
}

/** A saved video's review, as its Preview shows it. */
export interface VideoReview {
  saved_video_id: number;
  stage: VideoReviewStage;
  changes_requested: boolean;
  /** The reviewer's comment while the video is back in draft with changes requested. */
  comment: { note: string; stage: ReviewStage; by: string | null; at: string | null } | null;
  /** The caption to show: the one sent for approval (sent), or one AI wrote (ai) that wasn't sent yet. Null: none yet. */
  caption: {
    text: string;
    source: "ai" | "sent";
    from: VideoCaption["from"] | null;
    /** Where AI wrote it from, as one sentence (source ai). */
    note: string | null;
    written_at: string | null;
    written_by: string | null;
    /** The text it replaced, for Undo; null when there is none. */
    previous: string | null;
    not_in_video: NotInVideo[];
  } | null;
  /** Why the caption can't be written again now (in review, approved or posted), or null. */
  caption_locked: string | null;
  /** The video's file is saved (it can be sent for approval). */
  file_ready: boolean;
  /** While it is scheduled: when to post it (a reminder), and who set that. */
  scheduled_for: string | null;
  scheduled_by: string | null;
  /** Newest first. */
  history: VideoReviewStep[];
}

export function getVideoReview(token: string, savedId: number): Promise<VideoReview> {
  return request<VideoReview>(`/videos/saved/${savedId}/review`, {}, token);
}

/** Sends the caption (hashtags included, at most 3,000 characters) to Marketing for approval. */
export function submitVideoForReview(token: string, savedId: number, caption: string): Promise<VideoReview> {
  return request<VideoReview>(
    `/videos/saved/${savedId}/submit-for-review`,
    { method: "POST", body: JSON.stringify({ caption }) },
    token,
  );
}

/** A review step on the Video approvals page. */
export interface VideoReviewItem extends VideoReviewStep {
  saved_video_id: number;
  /** The kept video's id. */
  video_id: number;
  title: string;
  channel: string;
  /** The video on YouTube. */
  url: string;
  duration_seconds: number;
  /** A still from the saved video; pass it through apiUrl(). Null while it isn't saved. */
  poster_url: string | null;
  file_ready: boolean;
  /** The caption as sent, hashtags included. */
  caption: string;
  /** Its words that aren't from the video. */
  not_in_video: NotInVideo[];
  saved_by: string | null;
}

/** Review steps (pending ones by default) of the stages the user reviews, newest first. */
export function listVideoReviews(
  token: string,
  status: "pending" | "approved" | "rejected" = "pending",
): Promise<VideoReviewItem[]> {
  return request<VideoReviewItem[]>(`/videos/reviews${query({ status })}`, {}, token);
}

export function peekVideoReviews(status: "pending"): Copy<VideoReviewItem[]> | null {
  return peek(`/videos/reviews${query({ status })}`);
}

/** Marketing's approval sends the video on to the Director; the Director's makes it ready to post. */
export function approveVideoReview(token: string, reviewId: number): Promise<VideoReview> {
  return request<VideoReview>(`/videos/reviews/${reviewId}/approve`, { method: "POST" }, token);
}

/** Sends the video back with a comment (needed, at most 500 characters) saying what to change. */
export function rejectVideoReview(token: string, reviewId: number, note: string): Promise<VideoReview> {
  return request<VideoReview>(
    `/videos/reviews/${reviewId}/reject`,
    { method: "POST", body: JSON.stringify({ note }) },
    token,
  );
}

export function submitOwnTopic(
  token: string,
  industry: string,
  topicName: string,
  caption: string,
  shortBrief: string,
  sourceLink?: string,
): Promise<Topic> {
  return request<Topic>(
    "/topics/own",
    {
      method: "POST",
      body: JSON.stringify({
        industry,
        topic_name: topicName,
        caption,
        short_brief: shortBrief,
        source_link: sourceLink || undefined,
      }),
    },
    token,
  );
}

/** One topic, shaped like the items of listTopics (the Assistant's work panel shows the topic a chat is on). */
export function getTopic(token: string, topicId: number): Promise<TopicListItem> {
  return request<TopicListItem>(`/topics/${topicId}`, {}, token);
}

export function peekTopic(topicId: number): Copy<TopicListItem> | null {
  return peek(`/topics/${topicId}`);
}

/** The topics the signed-in person selected (the ones they like), the latest first. */
export function getSelectedTopics(token: string): Promise<{ topic_ids: number[] }> {
  return request<{ topic_ids: number[] }>("/topics/selected", {}, token);
}

export function peekSelectedTopics(): Copy<{ topic_ids: number[] }> | null {
  return peek("/topics/selected");
}

/** Selects a topic, or takes it off the person's selection; returns the selection as it is now. */
export function selectTopic(token: string, topicId: number, selected: boolean): Promise<{ topic_ids: number[] }> {
  return request<{ topic_ids: number[] }>(
    `/topics/${topicId}/selected`,
    { method: "PUT", body: JSON.stringify({ selected }) },
    token,
  );
}

export function listTopics(filters: TopicListFilters): Promise<TopicListResponse> {
  return request<TopicListResponse>(`/topics${query(filters)}`);
}

export function peekTopics(filters: TopicListFilters): Copy<TopicListResponse> | null {
  return peek(`/topics${query(filters)}`);
}

export function listOwnTopics(industry: string): Promise<OwnTopic[]> {
  return request<OwnTopic[]>(`/topics/own${query({ industry })}`);
}

export function peekOwnTopics(industry: string): Copy<OwnTopic[]> | null {
  return peek(`/topics/own${query({ industry })}`);
}

export function listSources(industry: string): Promise<Source[]> {
  return request<Source[]>(`/sources${query({ industry })}`);
}

export function peekSources(industry: string): Copy<Source[]> | null {
  return peek(`/sources${query({ industry })}`);
}

export function generateContent(
  token: string,
  topicIds: number[],
  platform: string = "LinkedIn",
  versionCount?: number,
  layout: string = "auto",
): Promise<{ results: GenerateContentResultItem[] }> {
  return request<{ results: GenerateContentResultItem[] }>(
    "/content/generate",
    {
      method: "POST",
      body: JSON.stringify({
        topic_ids: topicIds,
        platform,
        version_count: versionCount,
        layout,
      }),
    },
    token,
  );
}

export interface ContentPostFilters {
  topic_id?: number;
  industry?: string;
}

export function listContentPosts(filters: ContentPostFilters): Promise<ContentPostSummary[]> {
  return request<ContentPostSummary[]>(`/content/posts${query(filters)}`);
}

export function peekContentPosts(filters: ContentPostFilters): Copy<ContentPostSummary[]> | null {
  return peek(`/content/posts${query(filters)}`);
}

export function getContentPost(postId: number): Promise<ContentPostDetail> {
  return request<ContentPostDetail>(`/content/posts/${postId}`);
}

export function peekContentPost(postId: number): Copy<ContentPostDetail> | null {
  return peek(`/content/posts/${postId}`);
}

export function chooseVersion(
  token: string,
  postId: number,
  platform: string,
  versionNumber: number,
): Promise<ContentPostDetail> {
  return request<ContentPostDetail>(
    `/content/posts/${postId}/choose-version`,
    {
      method: "POST",
      body: JSON.stringify({ platform, version_number: versionNumber }),
    },
    token,
  );
}

// Sends the chosen version to Marketing for review; Marketing approves it on to the Director, and the
// Director's approval makes it ready to post (approveRequest). Nothing is posted by this call.
export function submitForReview(
  token: string,
  postId: number,
  platform: string,
  versionNumber: number,
): Promise<ContentPostDetail> {
  return request<ContentPostDetail>(
    `/content/posts/${postId}/submit-for-review`,
    {
      method: "POST",
      body: JSON.stringify({ platform, version_number: versionNumber }),
    },
    token,
  );
}

export interface ApprovalRequestItem {
  id: number;
  post_id: number;
  stage: "marketing" | "director";
  topic_name: string | null;
  caption: string | null;
  image_url: string | null;
  platform: string | null;
  version_number: number;
  status: string;
  requested_by: string;
  requested_by_email: string | null;
  requested_at: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_note: string | null;
  /** Why Approve would be refused (another version of the post is already approved). */
  approve_blocked: string | null;
}

export function listApprovalRequests(
  token: string,
  status: string = "pending",
  stage?: "marketing" | "director",
): Promise<ApprovalRequestItem[]> {
  return request<ApprovalRequestItem[]>(`/content/approval-requests${query({ status, stage })}`, {}, token);
}

export function peekApprovalRequests(status: "pending"): Copy<ApprovalRequestItem[]> | null {
  return peek(`/content/approval-requests${query({ status })}`);
}

/** One open approval request, of a post version or a video (backend/app/pending_reviews.py). */
export interface PendingReview {
  kind: "post" | "video";
  request_id: number;
  stage: ReviewStage;
  /** It waits for this person's review; otherwise they sent it and someone else reviews it. */
  for_me: boolean;
  requested_by: string;
  requested_at: string | null;
  post_id: number | null;
  video_id: number | null;
  version_number: number | null;
  platform: string | null;
  title: string;
  /** Its caption; only the start of it in the chat's card. */
  caption: string;
  /** Why Approve would be refused (another version of the post is already approved). */
  approve_blocked: string | null;
}

/** Everything waiting that the signed-in person reviews (by role) or sent, newest first. Any role. */
export function listPendingReviews(token: string): Promise<PendingReview[]> {
  return request<PendingReview[]>("/reviews/pending", {}, token);
}

export function approveRequest(token: string, requestId: number): Promise<ContentPostDetail> {
  return request<ContentPostDetail>(`/content/approval-requests/${requestId}/approve`, { method: "POST" }, token);
}

/** Sends the post back to its creator. The comment is required: it tells them what to change. */
export function rejectRequest(token: string, requestId: number, note: string): Promise<ContentPostDetail> {
  return request<ContentPostDetail>(
    `/content/approval-requests/${requestId}/reject`,
    { method: "POST", body: JSON.stringify({ note }) },
    token,
  );
}

/** Set or change the time to post (typed in IST, "2026-12-10 09:30"). Any role, once the Director approved. */
export function schedulePost(
  token: string,
  postId: number,
  platform: string,
  scheduledAtIst: string,
): Promise<ContentPostDetail> {
  return request<ContentPostDetail>(
    `/content/posts/${postId}/schedule`,
    { method: "POST", body: JSON.stringify({ platform, scheduled_at_ist: scheduledAtIst }) },
    token,
  );
}

export function unschedulePost(token: string, postId: number, platform: string): Promise<ContentPostDetail> {
  return request<ContentPostDetail>(
    `/content/posts/${postId}/unschedule`,
    { method: "POST", body: JSON.stringify({ platform }) },
    token,
  );
}

/** Someone posted it on LinkedIn and confirms it here, optionally with the link to the post. */
export function markPosted(
  token: string,
  postId: number,
  platform: string,
  postUrl?: string,
): Promise<ContentPostDetail> {
  return request<ContentPostDetail>(
    `/content/posts/${postId}/mark-posted`,
    { method: "POST", body: JSON.stringify({ platform, post_url: postUrl ?? null }) },
    token,
  );
}

export function listUsers(token: string): Promise<User[]> {
  return request<User[]>("/admin/users", {}, token);
}

export function peekUsers(): Copy<User[]> | null {
  return peek("/admin/users");
}

// ---- LinkedIn posting (backend app/linkedin.py; settings live in backend/.env) ----

export type LinkedInState =
  | "not_set_up"
  | "ready"
  | "expires_soon"
  | "token_expired"
  | "token_revoked"
  | "token_invalid"
  | "bad_client"
  | "missing_scopes"
  | "no_profile"
  | "no_page_access"
  | "unreachable";

export interface LinkedInStatus {
  state: LinkedInState;
  /** ready or expires_soon */
  can_post: boolean;
  /** What to do, as a sentence; null when ready. */
  message: string | null;
  configured: boolean;
  /** Names of the empty settings in backend/.env (never their values). */
  missing_settings: string[];
  /** "profile": the token owner's own profile; "page": the company page in LINKEDIN_ORGANIZATION_ID. */
  target: "profile" | "page" | null;
  organization_id: string | null;
  page_url: string | null;
  /** The profile's name, when posting to a personal profile. */
  author_name: string | null;
  /** Link to that profile on LinkedIn, when LinkedIn gave its public name. */
  profile_url: string | null;
  expires_at: string | null;
  days_left: number | null;
  missing_scopes: string[];
  checked_at: string;
}

export function linkedinStatus(token: string, refresh = false): Promise<LinkedInStatus> {
  return request<LinkedInStatus>(`/linkedin/status${refresh ? "?refresh=true" : ""}`, {}, token);
}

/** posted: it's on LinkedIn (post_url links it). rejected: LinkedIn refused, nothing posted. unknown: no answer came
 * back, so it may be on LinkedIn: check before trying again. */
export interface PublishOutcome {
  state: "posted" | "rejected" | "unknown";
  message: string;
  post_url: string | null;
}

/** Publish the post's approved version on LinkedIn now (anyone signed in). 409 when it can't be published;
 * `confirmNotPosted` after an unconfirmed try, once someone checked LinkedIn and it isn't there. */
export function publishPost(token: string, postId: number, confirmNotPosted = false): Promise<PublishOutcome> {
  return request<PublishOutcome>(
    `/linkedin/posts/${postId}/publish`,
    { method: "POST", body: JSON.stringify({ confirm_not_posted: confirmNotPosted }) },
    token,
  );
}

/** removed: deleted on LinkedIn too. moved_back: it was posted by hand, so only the app changed. */
export interface Removal {
  state: "removed" | "moved_back";
  message: string;
}

/** Take a posted post off LinkedIn; it goes back to Ready to post (Marketing Head, Director, Admin). `appOnly` for a
 * post someone posted by hand: only move it back. 409 when it can't, 502 with LinkedIn's reason; nothing changes then. */
export function removeFromLinkedIn(token: string, postId: number, appOnly = false): Promise<Removal> {
  return request<Removal>(
    `/linkedin/posts/${postId}/remove`,
    { method: "POST", body: JSON.stringify({ app_only: appOnly }) },
    token,
  );
}

/** One row of the Admin's Activity log. */
export interface ActivityItem {
  id: number;
  at: string | null;
  /** Who did it; null for a failed sign-in with an email no account has. */
  user: { id: number; name: string; email: string } | null;
  action: string;
  kind: "sign_in" | "posting" | "note" | "other";
  /** danger: refused or failed; warning: unclear (LinkedIn didn't confirm). */
  tone: "danger" | "warning" | null;
  /** What happened, as a plain line. */
  summary: string;
  /** What it was about; link is an app path while it still exists. */
  item: { title: string; link: string | null } | null;
  post_url: string | null;
  /** Short lines for the Details column: the email typed, the address it came from, LinkedIn's message. */
  extra: string[];
}

export interface ActivityPage {
  total: number;
  page: number;
  page_size: number;
  items: ActivityItem[];
}

export type ActivityKind = "all" | "sign_ins" | "posting" | "notes" | "assistant";

export interface ActivityFilters {
  kind: ActivityKind;
  userId: number | null;
  dateFrom: string | null;
  dateTo: string | null;
  page: number;
}

function activityPath({ kind, userId, dateFrom, dateTo, page }: ActivityFilters): string {
  return `/admin/activity${query({ kind, page, user_id: userId, date_from: dateFrom, date_to: dateTo })}`;
}

export function listActivity(token: string, filters: ActivityFilters): Promise<ActivityPage> {
  return request<ActivityPage>(activityPath(filters), {}, token);
}

export function peekActivity(filters: ActivityFilters): Copy<ActivityPage> | null {
  return peek(activityPath(filters));
}

export function updateUserRole(token: string, userId: number, role: string): Promise<User> {
  return request<User>(
    `/admin/users/${userId}/role`,
    { method: "PATCH", body: JSON.stringify({ role }) },
    token,
  );
}

export interface Notification {
  id: number;
  type: string;
  message: string;
  link: string | null;
  is_read: boolean;
  created_at: string | null;
}

export function listNotifications(token: string): Promise<Notification[]> {
  return request<Notification[]>("/notifications", {}, token);
}

export function markNotificationRead(token: string, id: number): Promise<Notification> {
  return request<Notification>(`/notifications/${id}/read`, { method: "POST" }, token);
}

export function markAllNotificationsRead(token: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>("/notifications/mark-all-read", { method: "POST" }, token);
}

export function getContentConfig(): Promise<ContentConfig> {
  return request<ContentConfig>("/content/config");
}

export function peekContentConfig(): Copy<ContentConfig> | null {
  return peek("/content/config");
}

export function regenerateVersion(
  token: string,
  postId: number,
  platform: string,
  versionNumber: number,
): Promise<ContentPostDetail> {
  return request<ContentPostDetail>(
    `/content/posts/${postId}/regenerate-version`,
    {
      method: "POST",
      body: JSON.stringify({ platform, version_number: versionNumber }),
    },
    token,
  );
}

export function deleteContentPost(token: string, postId: number): Promise<void> {
  return request<void>(`/content/posts/${postId}`, { method: "DELETE" }, token);
}

export interface ManualEditFields {
  caption?: string;
  hashtags?: string[];
  image_text?: string;
  post_description?: string;
}

// What the canvas handed back, either tool: `backgroundImageLink`/`layers`
// are set only when it came from the Layers tool (same background, new
// positions) - that's what keeps the resulting version layer-editable. Left
// unset (the AI-brush case), the backend clears layer data on that version
// instead, since that tool necessarily flattens the picture.
export interface StagedImage {
  imageLink: string;
  backgroundImageLink?: string | null;
  layers?: ImageLayer[] | null;
}

export function editVersionManual(
  token: string,
  postId: number,
  platform: string,
  versionNumber: number,
  fields: ManualEditFields,
  regenerateImage: boolean = false,
  staged: StagedImage | null = null,
): Promise<ContentPostDetail> {
  return request<ContentPostDetail>(
    `/content/posts/${postId}/edit-version-manual`,
    {
      method: "POST",
      body: JSON.stringify({
        platform,
        version_number: versionNumber,
        ...fields,
        regenerate_image: regenerateImage,
        staged_image_link: staged?.imageLink ?? null,
        staged_background_image_link: staged?.backgroundImageLink ?? null,
        staged_layers: staged?.layers ?? null,
      }),
    },
    token,
  );
}

// Replaces one version's hashtags in place - no new version, so the image
// stays. The backend refuses it (409) for a chosen or pending version.
export function updateVersionHashtags(
  token: string,
  postId: number,
  platform: string,
  versionNumber: number,
  hashtags: string[],
): Promise<ContentPostDetail> {
  return request<ContentPostDetail>(
    `/content/posts/${postId}/update-version-hashtags`,
    {
      method: "POST",
      body: JSON.stringify({ platform, version_number: versionNumber, hashtags }),
    },
    token,
  );
}

export function editVersionAI(
  token: string,
  postId: number,
  platform: string,
  versionNumber: number,
  changeRequest: string,
  regenerateImage: boolean = false,
  staged: StagedImage | null = null,
): Promise<ContentPostDetail> {
  return request<ContentPostDetail>(
    `/content/posts/${postId}/edit-version-ai`,
    {
      method: "POST",
      body: JSON.stringify({
        platform,
        version_number: versionNumber,
        change_request: changeRequest,
        regenerate_image: regenerateImage,
        staged_image_link: staged?.imageLink ?? null,
        staged_background_image_link: staged?.backgroundImageLink ?? null,
        staged_layers: staged?.layers ?? null,
      }),
    },
    token,
  );
}

export interface InpaintVariation {
  image_link: string;
  image_url: string;
}

export interface InpaintImageResult {
  mode: "fill" | "sticker";
  variations: InpaintVariation[];
}

export function inpaintImage(
  token: string,
  postId: number,
  imageLink: string,
  prompt: string,
  maskDataUrl: string,
  mode: "fill" | "sticker" = "fill",
  n?: number,
  imageBrief?: string | null,
): Promise<InpaintImageResult> {
  return request<InpaintImageResult>(
    `/content/posts/${postId}/inpaint-image`,
    {
      method: "POST",
      body: JSON.stringify({
        image_link: imageLink,
        prompt,
        mask_data_url: maskDataUrl,
        mode,
        n: n ?? null,
        image_brief: imageBrief ?? null,
      }),
    },
    token,
  );
}

export interface RenderLayersResult {
  image_link: string;
  image_url: string;
}

export function renderLayers(
  token: string,
  postId: number,
  backgroundImageLink: string,
  layers: ImageLayer[],
): Promise<RenderLayersResult> {
  return request<RenderLayersResult>(
    `/content/posts/${postId}/render-layers`,
    {
      method: "POST",
      body: JSON.stringify({ background_image_link: backgroundImageLink, layers }),
    },
    token,
  );
}

export function deleteVersion(
  token: string,
  postId: number,
  platform: string,
  versionNumber: number,
): Promise<ContentPostDetail> {
  return request<ContentPostDetail>(
    `/content/posts/${postId}/versions/${versionNumber}?${new URLSearchParams({ platform })}`,
    { method: "DELETE" },
    token,
  );
}

export function generateImage(
  token: string,
  postId: number,
  platform: string,
  versionNumber: number,
): Promise<ContentPostDetail> {
  return request<ContentPostDetail>(
    `/content/posts/${postId}/generate-image`,
    {
      method: "POST",
      body: JSON.stringify({ platform, version_number: versionNumber }),
    },
    token,
  );
}

export function imageUrl(path: string): string {
  return `${API_BASE_URL}${path}`;
}

export function listSelectedContent(industry?: string): Promise<SelectedContentItem[]> {
  return request<SelectedContentItem[]>(`/content/selected${query({ industry })}`);
}

export function peekSelectedContent(industry: string): Copy<SelectedContentItem[]> | null {
  return peek(`/content/selected${query({ industry })}`);
}

export interface AssetItem {
  id: number;
  name: string;
  asset_type: string;
  description: string;
  original_filename: string | null;
  file_extension: string;
  file_url: string;
  is_auto_compositable: boolean;
  created_at: string | null;
}

export interface AssetsConfig {
  suggested_asset_types: string[];
  raster_extensions: string[];
  naming_guidance: string;
}

export function getAssetsConfig(): Promise<AssetsConfig> {
  return request<AssetsConfig>("/assets/config");
}

export function peekAssetsConfig(): Copy<AssetsConfig> | null {
  return peek("/assets/config");
}

export function listAssets(): Promise<AssetItem[]> {
  return request<AssetItem[]>("/assets");
}

export function peekAssets(): Copy<AssetItem[]> | null {
  return peek("/assets");
}

export function uploadAsset(
  token: string,
  file: File,
  name: string,
  assetType: string,
  description: string,
): Promise<AssetItem> {
  const form = new FormData();
  form.append("file", file);
  form.append("name", name);
  form.append("asset_type", assetType);
  form.append("description", description);
  return request<AssetItem>("/assets/upload", { method: "POST", body: form }, token);
}

export type DescriptionLevel = "vague" | "needs_work" | "good" | "strong";

export interface DescriptionCheck {
  id: string;
  label: string;
  passed: boolean;
  hint: string;
}

export interface SimilarAsset {
  id: number;
  name: string;
  asset_type: string;
  description: string;
  similarity: number;
}

/** How well a description tells the agents when to use an asset, and whether it collides with another asset. */
export interface DescriptionAssessment {
  score: number;
  level: DescriptionLevel;
  checks: DescriptionCheck[];
  similar: SimilarAsset[];
  name_conflict: { id: number; name: string } | null;
  duplicate_description: { id: number; name: string } | null;
  /** Plain-sentence reasons the upload would be refused. */
  blocking: string[];
  max_length: number;
}

export function checkAssetDescription(
  token: string,
  body: { name: string; asset_type: string; description: string },
): Promise<DescriptionAssessment> {
  return request<DescriptionAssessment>(
    "/assets/check-description",
    { method: "POST", body: JSON.stringify(body) },
    token,
  );
}

export function suggestAssetDescription(
  token: string,
  body: { name: string; asset_type: string; filename: string | null; draft: string | null },
): Promise<{ description: string; assessment: DescriptionAssessment }> {
  return request<{ description: string; assessment: DescriptionAssessment }>(
    "/assets/suggest-description",
    { method: "POST", body: JSON.stringify(body) },
    token,
  );
}

export function deleteAsset(token: string, assetId: number): Promise<void> {
  return request<void>(`/assets/${assetId}`, { method: "DELETE" }, token);
}

/** Reads every link in the file and adds each as a source, with the category the file gives it. The file itself is not stored. */
export function uploadSource(token: string, industry: string, file: File): Promise<SourceImportResult> {
  const form = new FormData();
  form.append("file", file);
  form.append("industry", industry);
  return request<SourceImportResult>("/sources/upload", { method: "POST", body: form }, token);
}

/** Adds one link typed in by hand. No type: worked out from the link. No category: "Uncategorized". Marketing Head or Admin. */
export function addSource(
  token: string,
  industry: string,
  url: string,
  sourceType: string | null,
  category: string,
): Promise<Source> {
  return request<Source>(
    "/sources",
    { method: "POST", body: JSON.stringify({ industry, url, source_type: sourceType, category }) },
    token,
  );
}

/** Changes a source's link, type or category, with the same checks as adding one. Marketing Head or Admin. */
export function updateSource(
  token: string,
  sourceId: number,
  url: string,
  sourceType: string | null,
  category: string,
): Promise<Source> {
  return request<Source>(
    `/sources/${sourceId}`,
    { method: "PATCH", body: JSON.stringify({ url, source_type: sourceType, category }) },
    token,
  );
}

/** Removes a source so the agents stop reading it; topics and posts made from it stay. Marketing Head or Admin. */
export function deleteSource(token: string, sourceId: number): Promise<{ id: number; deleted: boolean }> {
  return request<{ id: number; deleted: boolean }>(`/sources/${sourceId}`, { method: "DELETE" }, token);
}

// ---------------------------------------------------------------------------
// The Assistant (backend/app/routers/assistant.py): chats, live replies, the notebook
// ---------------------------------------------------------------------------

/** One chat on the Assistant page (private to the person who started it). */
export interface AssistantChat {
  /** A random UUID: also the chat's page address. */
  id: string;
  title: string;
  created_at: string | null;
  updated_at: string | null;
  /** The reply being written right now, if any (the page re-attaches to it). */
  active_run_id: number | null;
}

export type AssistantBlock =
  | { type: "text"; text: string }
  | { type: "tool_use"; id: string; name: string; input: Record<string, unknown> }
  | {
      type: "tool_result";
      tool_use_id: string;
      content: { type: "text"; text: string }[];
      is_error?: boolean;
      /** Waiting: for the person's answers, or for their go-ahead on an action. */
      pending?: boolean;
    };

/** One of the Assistant's questions: 2-4 options, the recommended one first; people can also type their own. */
export interface AssistantQuestion {
  question: string;
  header: string;
  options: { label: string; description: string }[];
  multi_select: boolean;
}

/** What a tool call did, as its activity row shows it. */
/** A step an agent went through while a tool ran, with what came out of it. */
export interface AssistantStep {
  text: string;
  note?: string;
}

export interface AssistantToolActivity {
  /** The Content Agent's or the Research Agent's steps (calls before 28 Dec 2026 have none). */
  steps?: AssistantStep[];
  name: string;
  label: string;
  summary: string;
  ok: boolean;
}

/** An action the Assistant wants to take that waits for the person's Go ahead (making a post, submitting it). */
export interface AssistantConfirm {
  tool_use_id: string;
  name: string;
  input: Record<string, unknown>;
  /** The activity row's words for the action ("Making a post from topic 258"). */
  label: string;
  title: string;
  lines: string[];
  warnings: string[];
  decision: "approved" | "declined" | null;
  /** What the person typed instead of pressing a button, or with Not now. */
  note?: string;
  /** Go ahead was pressed and the action has run (its result is in the message). */
  ran?: boolean;
  /** Go ahead was pressed but the reply stopped before the action could run. */
  interrupted?: boolean;
}

/** A post the Assistant made or changed, shown as a card in the chat with a link to the Content page. */
export interface AssistantPostCard {
  kind: "post";
  /** made: a new post · changed: a new version from an edit · edited: a change made in the version itself ·
   * hashtags: a version's hashtags · image: a version's image was made · submitted: sent for review ·
   * posted: put on LinkedIn · scheduled: a time to post it was set · removed: deleted from LinkedIn */
  action: "made" | "changed" | "edited" | "hashtags" | "image" | "submitted" | "posted" | "scheduled" | "removed";
  post_id: number;
  title: string;
  status: string;
  /** The version made or changed; null when a whole post was made. */
  version_number: number | null;
  versions: number;
  /** The post on LinkedIn (posted cards, when LinkedIn gave its link). */
  post_url?: string;
  /** Scheduled cards: the time that was set (none on cards saved before 28 Dec 2026). */
  scheduled_for?: string;
  /** An edit's before and after (edited and changed cards; none on cards saved before 23 Dec 2026). */
  change?: AssistantPostChange;
}

/** One topic in the chat's topics card (backend/agent/tools/research.py topics_card). */
export interface AssistantFoundTopic {
  topic_id: number;
  rank: number;
  name: string;
  brief: string;
  score: number;
  pillar: string | null;
  source_name: string | null;
  source_link: string;
  /** How many sources it was built from. */
  sources: number;
  /** Found by the web search, not on a blog source. */
  from_web: boolean;
  /** Why a person should look at it before making a post; null when nothing is unclear. */
  review_reason: string | null;
  /** The newest post made from it when the card was made. */
  post_id: number | null;
  /** The day it was found (not for one run's topics, which share a day). */
  made_on?: string | null;
  /** Added by hand on the Topics page: it has no score. */
  by_hand?: boolean;
  /** The rest of the topic, for its popup (cards made before 28 Dec 2026 have none: the popup reads it then). */
  caption?: string;
  source_list?: TopicSourceItem[];
  citations?: TopicCitation[];
}

/** Every topic of a Research Agent run, the topics the person selected, or all the topics in the app, shown in the chat. */
export interface AssistantTopicsCard {
  kind: "topics";
  industry: string;
  ist_date: string;
  /** new: this run found them · today: today's saved run · earlier: today's run failed, the last good one ·
   * selected: the topics the person selected, from any run · all: every topic in the app · matching: the ones the person
   * asked for, by subject or period */
  made: "new" | "today" | "earlier" | "selected" | "all" | "matching";
  asked: number | null;
  notes: string[];
  /** How many there are, when the card shows only the newest (cards made before 29 Dec 2026 have none). */
  total?: number;
  topics: AssistantFoundTopic[];
}

/** One video in the chat's videos card (backend/agent/tools/videos.py videos_card). Whether it is saved or posted is not
 * in here: the page reads that when it shows the card. */
export interface AssistantFoundVideo {
  id: number;
  title: string;
  channel: string;
  url: string;
  duration_seconds: number | null;
  published_at: string | null;
}

/** The videos a Video Agent run kept (found), the ones the Assistant started saving (saved), or the ones the person
 * asked to see (listed). */
export interface AssistantVideosCard {
  kind: "videos";
  made: "found" | "saved" | "listed";
  industry: string | null;
  videos: AssistantFoundVideo[];
  /** Listed: how many there are (the card may show only the newest), and whether all the ones shown are saved. */
  total?: number;
  all_saved?: boolean;
  /** The videos the run looked at and did not keep. */
  left_out: { title: string; url: string; reason: string }[];
  notes: string[];
}

/** A video's LinkedIn caption the Assistant wrote, changed, only showed or sent for approval, or the video it started
 * posting on LinkedIn, scheduled or removed from LinkedIn (backend/agent/tools/videos.py). */
export interface AssistantCaptionCard {
  kind: "caption";
  made: "written" | "changed" | "same" | "submitted" | "posting" | "scheduled" | "removed";
  video: AssistantFoundVideo;
  /** The whole post text, hashtags included. */
  text: string;
  /** Its before and after, when it was changed. */
  change?: AssistantPostChange;
  /** Its words that aren't from the video. */
  not_in_video?: NotInVideo[];
  /** The part of the person's request that was left out, and why. */
  could_not?: string;
  /** Scheduled cards: the time that was set (none on cards saved before 28 Dec 2026). */
  scheduled_for?: string;
}

/** What a message written by the app itself, two minutes after a scheduled time, is about
 * (backend/agent/schedule_check.py). `id` is the post's id, or the video's. */
export interface AssistantScheduleCheck {
  kind: "post" | "video";
  id: number;
  scheduled_for: string;
}

/** The approval requests waiting when the person asked, by their role (backend/agent/tools/reviews.py). */
export interface AssistantReviewsCard {
  kind: "reviews";
  /** Their role reviews posts and videos. */
  reviewer: boolean;
  total: number;
  /** What waits for their review first, then what they sent. */
  items: PendingReview[];
}

/** One post in the chat's posts card, as it was when the card was made (backend/agent/tools/read.py find_posts). */
export interface AssistantListedPost {
  post_id: number;
  title: string;
  status: string;
  /** The approved version, else the chosen or first one; null when it has none. */
  version_number: number | null;
  /** The start of its caption. */
  caption: string;
  scheduled_for: string | null;
  posted_at: string | null;
  post_url: string | null;
}

/** Posts the person asked to see (found), or picks one from to post, schedule or take off LinkedIn. */
export interface AssistantPostListCard {
  kind: "post_list";
  purpose: "found" | "publish" | "schedule" | "remove";
  total: number;
  posts: AssistantListedPost[];
}

export type AssistantCard =
  | AssistantPostCard
  | AssistantTopicsCard
  | AssistantVideosCard
  | AssistantCaptionCard
  | AssistantReviewsCard
  | AssistantPostListCard;

/** One piece of an edit's before and after: a run of unchanged paragraphs (counted only), or a paragraph taken out or
 * put in. */
export type AssistantChangePart = { kind: "same"; count: number } | { kind: "removed" | "added"; text: string };

/** What an edit changed in a version's caption (backend/agent/tools/posts.py caption_change). */
export interface AssistantPostChange {
  /** The paragraph the change was asked for (1 = the first line), or null for a change to the whole caption. */
  paragraph: number | null;
  /** The caption in order, paragraph by paragraph. */
  parts: AssistantChangePart[];
  /** Only when the hashtags changed. */
  hashtags?: { before: string[]; after: string[] };
}

export interface AssistantMessage {
  id: number;
  parent_id: number | null;
  role: "user" | "assistant" | "tool";
  content: AssistantBlock[];
  /** pending: a tool message waiting for answers or a go-ahead; stopped: a reply cut off by Stop. */
  status: "complete" | "pending" | "stopped";
  meta: {
    run_id?: number;
    stop_reason?: string;
    tools?: Record<string, AssistantToolActivity>;
    questions?: AssistantQuestion[];
    tool_use_id?: string;
    answers?: Record<string, string>;
    answer_note?: string;
    confirm?: AssistantConfirm;
    cards?: AssistantCard[];
    /** The files sent with this message (or with the reply to a question or a "Go ahead?" card). */
    files?: AssistantFileRef[];
    /** Says whether a scheduled post or video went out. */
    schedule_check?: AssistantScheduleCheck;
  };
  created_at: string | null;
}

/** A file as a message lists it (backend/agent/files.py file_ref). */
export interface AssistantFileRef {
  id: number;
  name: string;
  /** The folder it came from, when a folder was added ("Q4/specs"); shown only. */
  folder: string | null;
  kind: "document" | "image";
  ext: string;
  /** "PDF", "Word document", "PNG image"… */
  type_name: string;
  size_bytes: number;
  /** How many parts of about 6,000 characters the Assistant reads it in. */
  parts: number;
}

/** A file someone added to their chat, as reference material for the Assistant (backend/agent/files.py file_dict). */
export interface AssistantFile extends AssistantFileRef {
  conversation_id: string;
  /** The message it was sent with; null while it waits in the message box. */
  message_id: number | null;
  status: "ready";
  error: string | null;
  /** Characters of text read from it (an image: its description). */
  chars: number;
  /** Only its first 200,000 characters were read. */
  cut: boolean;
  created_at: string | null;
}

export interface AssistantChatDetail extends AssistantChat {
  messages: AssistantMessage[];
}

export interface AssistantTurnStart {
  run_id: number;
  /** The new message, or the waiting message the answers or the go-ahead completed. */
  message: AssistantMessage;
}

export type AssistantNoteKind =
  | "rule"
  | "preference"
  | "decision"
  | "fact"
  | "glossary"
  | "open_question"
  /** How posts read: the Content and Edit Agents follow it. Anyone can change or archive one. */
  | "content_rule"
  /** A way Marketing builds a one-pager's page; the Content Agent picks one for each new version from the topic's
   * sources. Anyone can change or archive one; at most 12 live, title at most 30 characters. */
  | "content_angle";
export type AssistantNoteStatus = "active" | "open" | "resolved" | "archived";

/** A note in the Assistant's notebook, shared by every chat. */
export interface AssistantNote {
  id: number;
  kind: AssistantNoteKind;
  title: string;
  content: string;
  source_refs: string[];
  status: AssistantNoteStatus;
  created_by: "person" | "assistant";
  by_user_id: number | null;
  by_user_name: string | null;
  updated_by_name: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface AssistantNotebook {
  /** Marketing Head, Director and Admin can change and archive notes. */
  can_edit: boolean;
  notes: AssistantNote[];
}

export function listAssistantChats(token: string): Promise<AssistantChat[]> {
  return request<AssistantChat[]>("/assistant/conversations", {}, token);
}

/** The person's own latest messages in all their chats, oldest first. */
export function listAssistantPrompts(token: string): Promise<string[]> {
  return request<string[]>("/assistant/prompts", {}, token);
}

export function createAssistantChat(token: string, title?: string): Promise<AssistantChat> {
  return request<AssistantChat>("/assistant/conversations", { method: "POST", body: JSON.stringify({ title }) }, token);
}

export function getAssistantChat(token: string, chatId: string): Promise<AssistantChatDetail> {
  return request<AssistantChatDetail>(`/assistant/conversations/${chatId}`, {}, token);
}

export function renameAssistantChat(token: string, chatId: string, title: string): Promise<AssistantChat> {
  return request<AssistantChat>(
    `/assistant/conversations/${chatId}`,
    { method: "PATCH", body: JSON.stringify({ title }) },
    token,
  );
}

export function deleteAssistantChat(token: string, chatId: string): Promise<void> {
  return request<void>(`/assistant/conversations/${chatId}`, { method: "DELETE" }, token);
}

/** Sends a message with the chat's files in fileIds (added with uploadAssistantFile and not sent yet); a message can
 * be files alone. */
export function sendAssistantMessage(
  token: string,
  chatId: string,
  text: string,
  fileIds: number[] = [],
): Promise<AssistantTurnStart> {
  return request<AssistantTurnStart>(
    `/assistant/conversations/${chatId}/messages`,
    { method: "POST", body: JSON.stringify({ text, file_ids: fileIds }) },
    token,
  );
}

/** Adds a file to the chat (sent with the next message). The server checks it and reads its text, or describes an
 * image (a few seconds); a file it can't use is refused with the reason (400). `folder`: the folder it came from. */
export function uploadAssistantFile(
  token: string,
  chatId: string,
  file: File,
  folder: string | null,
  signal?: AbortSignal,
): Promise<AssistantFile> {
  const form = new FormData();
  form.append("file", file);
  if (folder) form.append("folder", folder);
  return request<AssistantFile>(
    `/assistant/conversations/${chatId}/files`,
    { method: "POST", body: form, signal },
    token,
  );
}

/** The chat's files, the oldest first: sent ones and ones waiting for the next message. */
export function listAssistantFiles(token: string, chatId: string): Promise<AssistantFile[]> {
  return request<AssistantFile[]>(`/assistant/conversations/${chatId}/files`, {}, token);
}

/** Removes a file from its chat (and from the server). Posts made with it keep what they took from it. */
export function deleteAssistantFile(token: string, fileId: number): Promise<void> {
  return request<void>(`/assistant/files/${fileId}`, { method: "DELETE" }, token);
}

/** The file as it was added (the chat's owner only). */
export async function downloadAssistantFile(token: string, fileId: number): Promise<Blob> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}/assistant/files/${fileId}/download`, {
      headers: { Authorization: `Bearer ${token}` },
    });
  } catch {
    throw new ApiError(0, NETWORK_ERROR_MESSAGE);
  }
  if (!res.ok) {
    let detail: unknown = undefined;
    try {
      detail = (await res.json())?.detail;
    } catch {
      // not JSON
    }
    const message = detailToMessage(detail) ?? (res.statusText || `Request failed (${res.status}).`);
    if (res.status === 401) unauthorizedHandler?.();
    throw new ApiError(res.status, res.status === 401 ? SESSION_EXPIRED_MESSAGE : message);
  }
  return res.blob();
}

export function answerAssistantQuestions(
  token: string,
  chatId: string,
  answers: Record<string, string>,
  note?: string,
): Promise<AssistantTurnStart> {
  return request<AssistantTurnStart>(
    `/assistant/conversations/${chatId}/answer`,
    { method: "POST", body: JSON.stringify({ answers, note: note || null }) },
    token,
  );
}

/** Go ahead (approved) or Not now on the action waiting in the chat; Go ahead runs it in the reply this starts. */
export function confirmAssistantAction(
  token: string,
  chatId: string,
  approved: boolean,
  note?: string,
): Promise<AssistantTurnStart> {
  return request<AssistantTurnStart>(
    `/assistant/conversations/${chatId}/confirm`,
    { method: "POST", body: JSON.stringify({ approved, note: note || null }) },
    token,
  );
}

export function stopAssistantReply(token: string, chatId: string): Promise<{ stopping: boolean }> {
  return request<{ stopping: boolean }>(`/assistant/conversations/${chatId}/stop`, { method: "POST" }, token);
}

/** The live stream of a reply (server-sent events), from event number `after` on. Read it with lib/agentStream. */
export function assistantEventsUrl(runId: number, after = 0): string {
  return apiUrl(`/assistant/runs/${runId}/events?after=${after}`);
}

export interface NotebookFilters {
  includeArchived: boolean;
}

const notebookPath = (filters: NotebookFilters) => `/assistant/notes${filters.includeArchived ? "?include_archived=true" : ""}`;

export function listAssistantNotes(token: string, filters: NotebookFilters): Promise<AssistantNotebook> {
  return request<AssistantNotebook>(notebookPath(filters), {}, token);
}

export function peekAssistantNotes(filters: NotebookFilters): Copy<AssistantNotebook> | null {
  return peek(notebookPath(filters));
}

export function createAssistantNote(
  token: string,
  note: { kind: AssistantNoteKind; title: string; content: string },
): Promise<AssistantNote> {
  return request<AssistantNote>("/assistant/notes", { method: "POST", body: JSON.stringify(note) }, token);
}

export function updateAssistantNote(
  token: string,
  noteId: number,
  changes: Partial<{ kind: AssistantNoteKind; title: string; content: string; status: AssistantNoteStatus }>,
): Promise<AssistantNote> {
  return request<AssistantNote>(`/assistant/notes/${noteId}`, { method: "PATCH", body: JSON.stringify(changes) }, token);
}

// ---------------------------------------------------------------------------
// Content rules (backend/app/content_rules.py): settings every post and edit follows; anyone signed in changes them
// ---------------------------------------------------------------------------

/** max null: no limit (a range whose most may be open, `open_high`). */
export type ContentRange = { min: number; max: number | null };
/** What a range change sends: no_max true removes its most. */
export type ContentRangeChange = { min: number; max?: number | null; no_max?: boolean };
export type ContentSettingValue = ContentRange | number | string[];

export interface ContentSetting {
  key: string;
  label: string;
  kind: "range" | "number" | "words";
  unit: string;
  help: string;
  /** What is allowed, in words. */
  allowed: string;
  /** The smallest and largest value allowed (a range: its fewest's smallest and its most's largest). */
  low: number;
  high: number;
  /** A range: the largest its fewest may be, and how far above the fewest its most must be. */
  min_high: number;
  gap: number;
  /** A range: its most may be left empty (no limit). */
  open_high: boolean;
  value: ContentSettingValue;
  value_text: string;
  default: ContentSettingValue;
  default_text: string;
  changed: boolean;
  changed_by: string | null;
  changed_at: string | null;
}

export interface ContentRules {
  settings: ContentSetting[];
  /** The rules fixed in the app: shown so people know them; a developer changes them. */
  fixed: { title: string; text: string }[];
  notes_count: number;
  notes_chars: number;
  notes_max: number;
  /** Above this many characters of style notes in all, the notebook says they are getting long. */
  notes_long_chars: number;
  /** False until the content_settings table is created. */
  can_save: boolean;
}

export function getContentRules(token: string): Promise<ContentRules> {
  return request<ContentRules>("/content/rules", {}, token);
}

export function peekContentRules(): Copy<ContentRules> | null {
  return peek("/content/rules");
}

export function changeContentSetting(
  token: string,
  key: string,
  change: { value?: ContentSettingValue | ContentRangeChange; add?: string[]; remove?: string[] },
): Promise<ContentRules> {
  return request<ContentRules>(`/content/rules/${key}`, { method: "PUT", body: JSON.stringify(change) }, token);
}

export function resetContentSetting(token: string, key: string): Promise<ContentRules> {
  return request<ContentRules>(`/content/rules/${key}`, { method: "DELETE" }, token);
}

// ---------------------------------------------------------------------------
// The Assistant's usage, for Admin (backend/agent/usage_report.py): numbers only, never what a chat says
// ---------------------------------------------------------------------------

export interface AssistantUsageCounts {
  chats: number;
  replies: number;
  /** The Assistant's own model calls (its steps, chat titles, summaries). */
  model_calls: number;
  /** The content pipeline's model calls while the Assistant made or edited posts. */
  pipeline_calls: number;
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  posts_made: number;
  edits: number;
  submits: number;
  errors: number;
}

export interface AssistantUsagePerson extends AssistantUsageCounts {
  user_id: number;
  name: string;
  role: string;
  last_used: string | null;
}

export interface AssistantUsageModel {
  model: string;
  /** "assistant" (the chat itself), "posts" (the content pipeline inside an action), "research" and
   * "videos" (the Research Agent and the Video Agent run from a chat) and/or "files" (describing the images people add
   * to their chats). */
  use: ("assistant" | "posts" | "research" | "videos" | "files")[];
  calls: number;
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
}

export interface AssistantUsage {
  days: number;
  since: string;
  totals: AssistantUsageCounts & { people: number };
  people: AssistantUsagePerson[];
  models: AssistantUsageModel[];
}

export interface AssistantRunRow {
  id: number;
  user_id: number;
  name: string;
  started_at: string | null;
  seconds: number | null;
  status: "running" | "done" | "waiting_user" | "stopped" | "error";
  steps: number;
  pipeline_calls: number;
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  /** What it did, in plain words ("Looked up topics"), with how many times and how many failed. */
  tools: { name: string; count: number; failed: number }[];
  error: string | null;
}

export interface AssistantRunsPage {
  total: number;
  page: number;
  page_size: number;
  items: AssistantRunRow[];
}

export interface AssistantUsageFilters {
  days: number;
}

export interface AssistantRunsFilters {
  days: number;
  userId: number | null;
  page: number;
}

const assistantUsagePath = ({ days }: AssistantUsageFilters) => `/admin/assistant/usage${query({ days })}`;
const assistantRunsPath = ({ days, userId, page }: AssistantRunsFilters) =>
  `/admin/assistant/runs${query({ days, page, user_id: userId })}`;

export function getAssistantUsage(token: string, filters: AssistantUsageFilters): Promise<AssistantUsage> {
  return request<AssistantUsage>(assistantUsagePath(filters), {}, token);
}

export function peekAssistantUsage(filters: AssistantUsageFilters): Copy<AssistantUsage> | null {
  return peek(assistantUsagePath(filters));
}

export function getAssistantRuns(token: string, filters: AssistantRunsFilters): Promise<AssistantRunsPage> {
  return request<AssistantRunsPage>(assistantRunsPath(filters), {}, token);
}

export function peekAssistantRuns(filters: AssistantRunsFilters): Copy<AssistantRunsPage> | null {
  return peek(assistantRunsPath(filters));
}
