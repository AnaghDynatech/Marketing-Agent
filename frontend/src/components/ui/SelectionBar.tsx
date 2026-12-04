import type { ReactNode } from "react";
import { Checkbox } from "@mantine/core";

// Floating bar for bulk actions: sticks to the bottom of the window while rows are
// selected. "{n} selected", a Clear link and the one primary action (passed as children).
export function SelectionBar({
  count,
  noun,
  onClear,
  children,
}: {
  count: number;
  /** Singular noun, e.g. "topic" -> "2 topics selected". */
  noun: string;
  onClear: () => void;
  children: ReactNode;
}) {
  if (count === 0) return null;
  return (
    <div className="ui-selection-bar-wrap">
      <div className="ui-selection-bar" role="region" aria-label="Selection">
        <Checkbox checked readOnly tabIndex={-1} aria-hidden="true" className="ui-selection-bar-check" />
        <span className="ui-selection-bar-count" aria-live="polite">
          {count} {noun}
          {count === 1 ? "" : "s"} selected
        </span>
        <span className="ui-selection-bar-sep" aria-hidden="true" />
        <button type="button" className="ui-selection-bar-clear" onClick={onClear}>
          Clear
        </button>
        {children}
      </div>
    </div>
  );
}
