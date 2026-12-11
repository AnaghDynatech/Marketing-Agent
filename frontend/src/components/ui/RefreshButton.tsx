import { IconRefresh } from "@tabler/icons-react";
import { IconButton } from "./IconButton";

export type RefreshAction = {
  /** What it reloads, e.g. "Refresh topics": the tooltip and the screen-reader name. */
  label: string;
  onClick: () => void;
  /** Spins (and blocks clicks) while the reload runs. */
  loading?: boolean;
};

// Reloads only the page's own data, never the whole site. What is on screen stays until the new data lands;
// the page decides what a failed reload shows (a toast, keeping the old data).
export function RefreshButton({ label, onClick, loading }: RefreshAction) {
  return (
    <IconButton label={label} onClick={onClick} loading={loading} aria-busy={loading || undefined}>
      <IconRefresh size={18} stroke={1.75} aria-hidden="true" />
    </IconButton>
  );
}
