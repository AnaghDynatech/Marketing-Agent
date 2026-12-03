import type { ReactNode } from "react";
import type { Icon } from "@tabler/icons-react";

// Empty state: icon tile, title, one sentence of why, one optional action.
// `compact` for use inside a card; `card` draws its own raised card.
export function EmptyPanel({
  icon: PanelIcon,
  title,
  description,
  action,
  compact,
  card,
}: {
  icon?: Icon;
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  compact?: boolean;
  card?: boolean;
}) {
  return (
    <div className={card ? "ui-empty ui-empty-card" : "ui-empty"} data-compact={compact || undefined}>
      {PanelIcon && (
        <span className="ui-empty-icon" aria-hidden="true">
          <PanelIcon size={22} stroke={1.75} />
        </span>
      )}
      <p className="ui-empty-title">{title}</p>
      {description && <p className="ui-empty-description">{description}</p>}
      {action && <div className="ui-empty-action">{action}</div>}
    </div>
  );
}
