import { useId, useState, type ReactNode } from "react";
import { Button } from "@mantine/core";
import { IconChevronDown, IconChevronUp } from "@tabler/icons-react";
import { Notice, type NoticeTone } from "./Notice";

export interface ListNoticeItem {
  key: string;
  content: ReactNode;
}

// A Notice that sums up a list ("3 warnings", "2 videos left out") and opens it with Show / Hide.
export function ListNotice({
  tone = "info",
  label,
  items,
  action,
  defaultOpen = false,
}: {
  tone?: NoticeTone;
  /** The one-line summary, e.g. "2 topics left out by the scope judge". */
  label: ReactNode;
  items: ListNoticeItem[];
  /** An extra action after Show / Hide (e.g. Dismiss). */
  action?: ReactNode;
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const listId = useId();
  if (items.length === 0) return null;
  return (
    <Notice
      tone={tone}
      action={
        <span className="ui-list-notice-actions">
          <Button
            variant="subtle"
            size="compact-sm"
            aria-expanded={open}
            aria-controls={listId}
            rightSection={
              open ? (
                <IconChevronUp size={16} stroke={1.75} aria-hidden="true" />
              ) : (
                <IconChevronDown size={16} stroke={1.75} aria-hidden="true" />
              )
            }
            onClick={() => setOpen((v) => !v)}
          >
            {open ? "Hide" : "Show"}
          </Button>
          {action}
        </span>
      }
      details={
        open ? (
          <ul className="ui-notice-details" id={listId}>
            {items.map((item) => (
              <li key={item.key}>{item.content}</li>
            ))}
          </ul>
        ) : null
      }
    >
      <span className="ui-tabular">{label}</span>
    </Notice>
  );
}

// One left-out item: its title (a link when there is one) and why it was left out.
export function LeftOutLine({ title, url, reason }: { title: string; url?: string | null; reason: string }) {
  return (
    <>
      {url ? (
        <a className="ui-list-notice-link" href={url} target="_blank" rel="noreferrer">
          {title}
          <span className="sr-only"> (opens in a new tab)</span>
        </a>
      ) : (
        <span className="ui-list-notice-title">{title}</span>
      )}
      : {reason}
    </>
  );
}
