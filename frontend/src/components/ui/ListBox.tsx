import type { ReactNode } from "react";
import { Avatar } from "./Avatar";
import { ExternalLink } from "./ExternalLink";

// A boxed list with hairlines between rows; scrolls inside after about 6 rows.
export function ListBox({ children, label, busy }: { children: ReactNode; label: string; busy?: boolean }) {
  return (
    <ul className="ui-listbox" aria-label={label} aria-busy={busy || undefined}>
      {children}
    </ul>
  );
}

// Row: title, caption (2 lines), meta (author avatar + name, date, optional link).
export function ListBoxRow({
  title,
  caption,
  author,
  date,
  link,
}: {
  title: string;
  caption?: string;
  author?: string | null;
  date?: string;
  link?: string | null;
}) {
  return (
    <li className="ui-listbox-row">
      <p className="ui-listbox-title">{title}</p>
      {caption && <p className="ui-listbox-caption">{caption}</p>}
      <div className="ui-listbox-meta">
        <Avatar name={author} size="xs" />
        <span className="ui-listbox-author">{author || "Unknown author"}</span>
        {date && (
          <>
            <span className="ui-listbox-sep" aria-hidden="true" />
            <span className="ui-listbox-date">{date}</span>
          </>
        )}
        {link ? (
          <ExternalLink href={link} size="sm">
            Open source
          </ExternalLink>
        ) : null}
      </div>
    </li>
  );
}

export function ListBoxRowSkeleton() {
  return (
    <li className="ui-listbox-row" aria-hidden="true">
      <p className="ui-listbox-title">
        <span className="ui-sk ui-sk-text">A submitted topic title of typical length</span>
      </p>
      <p className="ui-listbox-caption">
        <span className="ui-sk ui-sk-text">A caption that explains what the topic is about in one line.</span>
      </p>
      <div className="ui-listbox-meta">
        <span className="ui-sk ui-avatar" data-size="xs" />
        <span className="ui-sk ui-sk-text">Author name · 2 Dec 2026</span>
      </div>
    </li>
  );
}
