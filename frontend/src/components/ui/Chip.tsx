import type { ReactNode } from "react";

// Small 12px/600 label for counts, ranks and kinds. Tones: neutral (default) and rank (blue tint).
export function Chip({
  tone = "neutral",
  icon,
  children,
  label,
}: {
  tone?: "neutral" | "rank";
  icon?: ReactNode;
  children: ReactNode;
  /** Accessible name when the visible text is terse (e.g. "#1" -> "Rank 1"). */
  label?: string;
}) {
  return (
    <span className="ui-chip" data-tone={tone} aria-label={label} role={label ? "img" : undefined}>
      {icon}
      {children}
    </span>
  );
}
