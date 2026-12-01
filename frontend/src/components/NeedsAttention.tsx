import { Alert } from "@mantine/core";
import { IconAlertTriangle, IconAlertCircle } from "@tabler/icons-react";
import type { ReactNode } from "react";

export type NeedsAttentionTone = "warning" | "danger";

/**
 * Shared "needs a look" notice for missing_info / grounding_warning /
 * validation_warnings - one visual pattern for all three instead of the
 * mix of inline Alert and hidden-behind-icon Popover the app used before
 * (see the Step 1 audit). Shown inline, not behind a click.
 */
export function NeedsAttention({
  children,
  title,
  tone = "warning",
}: {
  children: ReactNode;
  title?: string;
  tone?: NeedsAttentionTone;
}) {
  const Icon = tone === "danger" ? IconAlertCircle : IconAlertTriangle;
  return (
    <Alert
      icon={<Icon size={18} />}
      title={title}
      styles={{
        root: {
          backgroundColor: `var(--status-${tone}-bg)`,
          borderColor: `var(--status-${tone}-border)`,
        },
        title: { color: `var(--status-${tone}-text)` },
        icon: { color: `var(--status-${tone}-solid)` },
        message: { color: `var(--status-${tone}-text)` },
      }}
    >
      {children}
    </Alert>
  );
}
