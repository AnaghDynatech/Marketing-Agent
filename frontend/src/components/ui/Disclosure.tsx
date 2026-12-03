import { useId, useState, type ReactNode } from "react";
import { Collapse } from "@mantine/core";
import { IconChevronDown } from "@tabler/icons-react";

// A nested collapsible section: a full-width toggle row with a chevron, content below.
export function Disclosure({
  title,
  meta,
  children,
  defaultOpen = false,
}: {
  title: string;
  meta?: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const panelId = useId();
  return (
    <div className="ui-disclosure" data-open={open || undefined}>
      <button
        type="button"
        className="ui-disclosure-toggle"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((v) => !v)}
      >
        <IconChevronDown className="ui-disclosure-chevron" size={16} stroke={1.75} aria-hidden="true" />
        <span className="ui-disclosure-title">{title}</span>
        {meta && <span className="ui-disclosure-meta">{meta}</span>}
      </button>
      <Collapse expanded={open} transitionDuration={180}>
        <div className="ui-disclosure-panel" id={panelId}>
          {children}
        </div>
      </Collapse>
    </div>
  );
}
