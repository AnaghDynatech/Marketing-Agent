import type { ReactNode } from "react";
import type { Icon } from "@tabler/icons-react";

export interface SummaryMetric {
  label: string;
  value: ReactNode;
}

// Info-tinted strip at the top of a result: tile, eyebrow, title, caption,
// inline metrics (a <dl>), one action on the right.
export function SummaryBanner({
  icon: TileIcon,
  eyebrow,
  title,
  caption,
  metrics,
  action,
  label,
}: {
  icon: Icon;
  eyebrow: string;
  title: ReactNode;
  caption?: ReactNode;
  metrics: SummaryMetric[];
  action?: ReactNode;
  label?: string;
}) {
  return (
    <section className="ui-summary-banner" aria-label={label ?? eyebrow}>
      <div className="ui-summary-banner-lead">
        <span className="ui-tile" data-size="md" aria-hidden="true">
          <TileIcon size={20} stroke={1.75} />
        </span>
        <div className="ui-summary-banner-text">
          <span className="ui-summary-banner-eyebrow">{eyebrow}</span>
          <p className="ui-summary-banner-title">{title}</p>
          {caption && <p className="ui-summary-banner-caption">{caption}</p>}
        </div>
      </div>
      <dl className="ui-summary-banner-metrics">
        {metrics.map((m) => (
          <div className="ui-summary-banner-metric" key={m.label}>
            <dt>{m.label}</dt>
            <dd>{m.value}</dd>
          </div>
        ))}
      </dl>
      {action && <div className="ui-summary-banner-action">{action}</div>}
    </section>
  );
}

// Same footprint while today's run loads: real labels, shimmered values.
export function SummaryBannerSkeleton({ icon, eyebrow, metricLabels }: { icon: Icon; eyebrow: string; metricLabels: string[] }) {
  return (
    <div aria-busy="true">
      <SummaryBanner
        icon={icon}
        eyebrow={eyebrow}
        label={`${eyebrow} (loading)`}
        title={<span className="ui-sk ui-sk-text">10 topics for IT</span>}
        caption={<span className="ui-sk ui-sk-text">Ranked by relevance to your sources</span>}
        metrics={metricLabels.map((label) => ({ label, value: <span className="ui-sk ui-sk-text">Completed</span> }))}
        action={<span className="ui-sk ui-sk-text ui-sk-button">Open in Topics</span>}
      />
    </div>
  );
}
