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

export type StatusKind = "post" | "version" | "run" | "approval" | "hook" | "placement";

const STATUS: Record<StatusKind, Record<string, StatusInfo>> = {
  // Post / platform status (backend values)
  post: {
    Drafting: { label: "Drafting", tone: "neutral" },
    "Awaiting approval": { label: "Awaiting approval", tone: "warning" },
    Approved: { label: "Approved", tone: "success" },
  },
  // Version, derived from booleans with versionStatusValue()
  version: {
    draft: { label: "Draft", tone: "neutral" },
    pending_approval: { label: "Pending approval", tone: "warning" },
    chosen: { label: "Chosen", tone: "success" },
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
};

/** Label and tone for a status value; anything unknown shows its raw value, neutral. */
export function getStatus(kind: StatusKind, value: string | null | undefined): StatusInfo {
  const raw = value ?? "";
  return STATUS[kind][raw] ?? { label: raw || "Unknown", tone: "neutral" };
}

export function versionStatusValue(version: { is_chosen: boolean; pending_approval: boolean }): string {
  if (version.is_chosen) return "chosen";
  if (version.pending_approval) return "pending_approval";
  return "draft";
}

export const hookStatusValue = (fits: boolean) => (fits ? "fits" : "too_long");
export const placementStatusValue = (eligible: boolean) => (eligible ? "eligible" : "reference_only");

// ---------------------------------------------------------------------------
// Roles
// ---------------------------------------------------------------------------
export const ROLE_LABELS: Record<string, string> = {
  user: "User",
  marketing_head: "Marketing Head",
  admin: "Admin",
};

export const ROLE_OPTIONS = Object.entries(ROLE_LABELS).map(([value, label]) => ({ value, label }));

/** "Marketing Head" for "marketing_head"; unknown roles show their raw value. */
export function roleLabel(role: string | null | undefined): string {
  if (!role) return "Unknown role";
  return ROLE_LABELS[role] ?? role;
}
