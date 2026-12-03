import { useId, type ReactNode } from "react";
import { Chip } from "./Chip";

// A titled card: title 14px/600 (+ optional count chip), caption, actions on the right.
export function SectionCard({
  title,
  caption,
  count,
  actions,
  children,
  busy,
}: {
  title: string;
  caption?: ReactNode;
  count?: number;
  actions?: ReactNode;
  children: ReactNode;
  busy?: boolean;
}) {
  const titleId = useId();
  return (
    <section className="ui-section-card" aria-labelledby={titleId} aria-busy={busy || undefined}>
      <div className="ui-section-card-head">
        <div className="ui-section-card-heading">
          <h2 className="ui-section-card-title" id={titleId}>
            {title}
            {count !== undefined && <Chip>{count}</Chip>}
          </h2>
          {caption && <p className="ui-section-card-caption">{caption}</p>}
        </div>
        {actions && <div className="ui-section-card-actions">{actions}</div>}
      </div>
      {children}
    </section>
  );
}

// A heading row between blocks: title + optional count chip, hint on the right.
export function SectionHeading({
  id,
  title,
  count,
  aside,
}: {
  id?: string;
  title: string;
  count?: number;
  aside?: ReactNode;
}) {
  return (
    <div className="ui-section-heading">
      <h2 className="ui-section-heading-title" id={id}>
        {title}
        {count !== undefined && <Chip>{count}</Chip>}
      </h2>
      {aside && <span className="ui-section-heading-aside">{aside}</span>}
    </div>
  );
}

// Inner band of controls on --surface-subtle, aligned to the bottom; stacks at <=780px.
export function FilterBand({ children }: { children: ReactNode }) {
  return <div className="ui-filter-band">{children}</div>;
}

export function FilterBandSpacer() {
  return <span className="ui-filter-band-spacer" aria-hidden="true" />;
}
