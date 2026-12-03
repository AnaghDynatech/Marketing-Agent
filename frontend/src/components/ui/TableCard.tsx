import { useId, type ReactNode } from "react";

// A card that holds a table: toolbar (title + one-line summary left, actions right),
// optional filter row, the table flush to the edges, optional footer.
export function TableCard({
  title,
  summary,
  actions,
  filters,
  children,
  footer,
  busy,
}: {
  title: string;
  summary?: ReactNode;
  actions?: ReactNode;
  filters?: ReactNode;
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
          </h2>
          {summary && <p className="ui-table-card-summary">{summary}</p>}
        </div>
        {filters && <div className="ui-table-card-filters">{filters}</div>}
        {actions && <div className="ui-table-card-actions">{actions}</div>}
      </div>
      <div className="ui-table-card-body">{children}</div>
      {footer && <div className="ui-table-card-footer">{footer}</div>}
    </section>
  );
}
