import type { ReactNode } from "react";

// Data-age pill: green dot when there is fresh data ("Researched today at 09:12 IST"),
// grey dot when there is none yet. `loading` shimmers the text in place.
export function FreshnessIndicator({
  state,
  children,
  loading,
}: {
  state: "fresh" | "none";
  children: ReactNode;
  loading?: boolean;
}) {
  return (
    <span className="ui-freshness" data-state={state} role="status" aria-busy={loading || undefined}>
      <span className="ui-freshness-dot" aria-hidden="true" />
      <span className={loading ? "ui-sk ui-sk-text" : undefined}>{children}</span>
    </span>
  );
}
