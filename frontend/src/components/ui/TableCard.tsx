import { useId, type ReactNode } from "react";
import { Chip } from "./Chip";

// A card that holds a table: toolbar (title + one-line summary left, actions right),
// optional filter row (`filters` inline in the toolbar, `band` as its own row), the table
// flush to the edges, optional footer.
export function TableCard({
  title,
  count,
  summary,
  actions,
  filters,
  band,
  children,
  footer,
  busy,
}: {
  title: string;
  /** Total shown as a small chip after the title. */
  count?: number;
  summary?: ReactNode;
  actions?: ReactNode;
  filters?: ReactNode;
  /** A full-width row of filter fields between the toolbar and the table. */
  band?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  busy?: boolean;
}) {
  const titleId = useId();
  return (
    <section className="ui-table-card" aria-labelledby={titleId} aria-busy={busy || undefined}>
      <div className="ui-table-card-toolbar">
        <div className="ui-table-card-heading">
          <h2 className="ui-table-card-title" id={titleId}>
            {title}
            {count !== undefined && <Chip label={`${count} in total`}>{count}</Chip>}
          </h2>
          {summary && <p className="ui-table-card-summary">{summary}</p>}
        </div>
        {filters && <div className="ui-table-card-filters">{filters}</div>}
        {actions && <div className="ui-table-card-actions">{actions}</div>}
      </div>
      {band}
      <div className="ui-table-card-body">{children}</div>
      {footer && <div className="ui-table-card-footer">{footer}</div>}
    </section>
  );
}
