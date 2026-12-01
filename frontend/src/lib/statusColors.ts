// Centralizes every status -> colour decision this app makes, so the same
// status renders with the same colour everywhere it appears, from one
// place instead of three near-identical copies. Every value below
// reproduces exactly what each call site used before this module existed -
// nothing here changes a rendered colour.

export const CONTENT_STATUS_COLOR: Record<string, string> = {
  Drafting: "gray",
  "Awaiting approval": "yellow",
  Approved: "green",
};

export const RESEARCH_RUN_STATUS_COLOR: Record<string, string> = {
  ok: "green",
  partial: "yellow",
  failed: "red",
  in_progress: "violet",
};

export const CHOSEN_BADGE_COLOR = "green";

export const AUTO_COMPOSITABLE_COLOR = "green";
export const NOT_AUTO_COMPOSITABLE_COLOR = "gray";

export function hookFitsColor(fits: boolean): string {
  return fits ? "green" : "red";
}
