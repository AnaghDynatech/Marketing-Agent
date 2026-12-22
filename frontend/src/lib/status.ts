// Every status -> label + tone decision, defined once (replaces lib/statusColors.ts,
// which stays until Phase 5 while pages migrate). Rendered only through StatusChip.
// Tone meaning is the same everywhere: success = done/healthy, warning = needs a look,
// danger = failed/needs action, info = information or running, neutral = unknown/n.a.
// Always show the label; colour is never the only signal.

export type Tone = "success" | "warning" | "danger" | "info" | "neutral";

export interface StatusInfo {
  label: string;
  tone: Tone;
}

export type StatusKind = "post" | "version" | "run" | "approval" | "hook" | "placement" | "video" | "linkedin";

const STATUS: Record<StatusKind, Record<string, StatusInfo>> = {
  // Post / platform status (backend values)
  // Drafting -> Awaiting approval -> Marketing approval -> Director approval -> Ready to post -> Scheduled -> Posted
  post: {
    Drafting: { label: "Drafting", tone: "neutral" },
    "Awaiting approval": { label: "Awaiting approval", tone: "warning" },
    "Marketing approval": { label: "Marketing approval", tone: "warning" },
    "Director approval": { label: "Director approval", tone: "info" },
    "Ready to post": { label: "Ready to post", tone: "success" },
    Scheduled: { label: "Scheduled", tone: "info" },
    Posted: { label: "Posted", tone: "success" },
  },
  // Version, derived from booleans with versionStatusValue()
  version: {
    draft: { label: "Draft", tone: "neutral" },
    chosen: { label: "Requested", tone: "info" },
    pending_approval: { label: "In review", tone: "warning" },
    approved: { label: "Approved", tone: "success" },
  },
  // Research run
  run: {
    ok: { label: "Completed", tone: "success" },
    partial: { label: "Partly completed", tone: "warning" },
    failed: { label: "Failed", tone: "danger" },
    in_progress: { label: "Running", tone: "info" },
  },
  // Approval request
  approval: {
    pending: { label: "Pending", tone: "warning" },
    approved: { label: "Approved", tone: "success" },
    rejected: { label: "Rejected", tone: "danger" },
  },
  // Hook length
  hook: {
    fits: { label: "Hook fits", tone: "success" },
    too_long: { label: "Hook too long", tone: "warning" },
  },
  // Brand asset placement
  placement: {
    eligible: { label: "Auto-placement", tone: "info" },
    reference_only: { label: "Reference only", tone: "neutral" },
  },
  // Saved video, from videoStatusValue(): its file, then its caption's review (Marketing, then the Director)
  video: {
    saving: { label: "Saving", tone: "info" },
    failed: { label: "Couldn't save", tone: "danger" },
    draft: { label: "Draft", tone: "neutral" },
    changes_requested: { label: "Changes requested", tone: "danger" },
    marketing_review: { label: "In Marketing review", tone: "warning" },
    director_review: { label: "In Director review", tone: "info" },
    ready_to_post: { label: "Ready to post", tone: "success" },
    scheduled: { label: "Scheduled", tone: "info" },
    posted: { label: "Posted", tone: "success" },
  },
  // Whether the app can post to LinkedIn now (backend app/linkedin.py status states)
  linkedin: {
    not_set_up: { label: "Not set up", tone: "neutral" },
    ready: { label: "Ready", tone: "success" },
    expires_soon: { label: "Expires soon", tone: "warning" },
    token_expired: { label: "Token expired", tone: "danger" },
    token_revoked: { label: "Token revoked", tone: "danger" },
    token_invalid: { label: "Token not recognised", tone: "danger" },
    bad_client: { label: "App ID or secret refused", tone: "danger" },
    missing_scopes: { label: "Missing permissions", tone: "danger" },
    no_profile: { label: "Profile unknown", tone: "danger" },
    no_page_access: { label: "No page access", tone: "danger" },
    unreachable: { label: "LinkedIn unreachable", tone: "warning" },
  },
};

/** Label and tone for a status value; anything unknown shows its raw value, neutral. */
export function getStatus(kind: StatusKind, value: string | null | undefined): StatusInfo {
  const raw = value ?? "";
  return STATUS[kind][raw] ?? { label: raw || "Unknown", tone: "neutral" };
}

export function versionStatusValue(version: { is_chosen: boolean; pending_approval: boolean; is_approved?: boolean }): string {
  if (version.is_approved) return "approved";
  if (version.pending_approval) return "pending_approval";
  if (version.is_chosen) return "chosen";
  return "draft";
}

/** Board columns, in order. Approved posts leave the board and show on the Approved page. */
export const BOARD_STATUSES = ["Drafting", "Awaiting approval", "Marketing approval", "Director approval"] as const;
/** Statuses of a post the Director approved: they live on the Approved page. */
export const APPROVED_STATUSES = ["Ready to post", "Scheduled", "Posted"] as const;

/** The review stages a role can act on (the server enforces the same rule). Admin can act at either. */
export function reviewStagesFor(role: string | null | undefined): ("marketing" | "director")[] {
  if (role === "admin") return ["marketing", "director"];
  if (role === "marketing_head") return ["marketing"];
  if (role === "director") return ["director"];
  return [];
}

/** Who may take a posted post or video off LinkedIn again, or delete in the app something that is on LinkedIn (the
 * server enforces the same rule). Anyone signed in can publish, schedule, or post by hand and confirm it. */
export function canRemoveFromLinkedIn(role: string | null | undefined): boolean {
  return role === "marketing_head" || role === "director" || role === "admin";
}

/** Who may add and delete sources (the server enforces the same rule). Everyone signed in can see them. */
export function canManageSources(role: string | null | undefined): boolean {
  return role === "marketing_head" || role === "admin";
}

/** Review stage as people say it. */
export const STAGE_LABELS: Record<string, string> = { marketing: "Marketing", director: "Director" };
export const stageLabel = (stage: string | null | undefined) => (stage ? STAGE_LABELS[stage] ?? stage : "");

export const hookStatusValue = (fits: boolean) => (fits ? "fits" : "too_long");

/** A saved video's status for StatusChip kind "video": its file first (saving, failed), then its caption's review. */
export function videoStatusValue(saved: { status: string; review_stage: string; changes_requested: boolean }): string {
  if (saved.status !== "ready") return saved.status;
  if (saved.changes_requested) return "changes_requested";
  return saved.review_stage;
}
export const placementStatusValue = (eligible: boolean) => (eligible ? "eligible" : "reference_only");

// ---------------------------------------------------------------------------
// Roles
// ---------------------------------------------------------------------------
export const ROLE_LABELS: Record<string, string> = {
  user: "User",
  marketing_head: "Marketing Head",
  director: "Director",
  admin: "Admin",
};

export const ROLE_OPTIONS = Object.entries(ROLE_LABELS).map(([value, label]) => ({ value, label }));

/** "Marketing Head" for "marketing_head"; unknown roles show their raw value. */
export function roleLabel(role: string | null | undefined): string {
  if (!role) return "Unknown role";
  return ROLE_LABELS[role] ?? role;
}
