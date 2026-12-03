import type { ReactNode } from "react";
import { IconExternalLink } from "@tabler/icons-react";

// Link to an outside page: opens in a new tab, trailing external icon, says so to screen readers.
export function ExternalLink({ href, children, size = "md" }: { href: string; children: ReactNode; size?: "sm" | "md" }) {
  return (
    <a className="ui-link" data-size={size} href={href} target="_blank" rel="noreferrer">
      {children}
      <IconExternalLink size={14} stroke={1.75} aria-hidden="true" />
      <span className="sr-only"> (opens in a new tab)</span>
    </a>
  );
}
