import { Badge } from "@mantine/core";
import type { ReactNode } from "react";

export type StatusTone = "success" | "warning" | "danger" | "info" | "neutral";

const TONE_VARS: Record<StatusTone, { bg: string; text: string; border: string }> = {
  success: {
    bg: "var(--status-success-bg)",
    text: "var(--status-success-text)",
    border: "var(--status-success-border)",
  },
  warning: {
    bg: "var(--status-warning-bg)",
    text: "var(--status-warning-text)",
    border: "var(--status-warning-border)",
  },
  danger: {
    bg: "var(--status-danger-bg)",
    text: "var(--status-danger-text)",
    border: "var(--status-danger-border)",
  },
  info: {
    bg: "var(--status-info-bg)",
    text: "var(--status-info-text)",
    border: "var(--status-info-border)",
  },
  neutral: {
    bg: "var(--status-neutral-bg)",
    text: "var(--status-neutral-text)",
    border: "var(--status-neutral-border)",
  },
};

/**
 * Status/tone chip built on Mantine's Badge, styled through this app's
 * semantic status tokens instead of a literal Mantine colour name, so
 * every "what does this status mean" decision lives in tokens.css.
 */
export function StatusChip({ tone, children }: { tone: StatusTone; children: ReactNode }) {
  const vars = TONE_VARS[tone];
  return (
    <Badge
      variant="light"
      radius="sm"
      styles={{
        root: {
          backgroundColor: vars.bg,
          color: vars.text,
          border: `1px solid ${vars.border}`,
        },
      }}
    >
      {children}
    </Badge>
  );
}
