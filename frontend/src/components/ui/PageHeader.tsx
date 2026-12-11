import type { ReactNode } from "react";
import { IconArrowLeft, type Icon } from "@tabler/icons-react";
import { IconButton } from "./IconButton";
import { RefreshButton, type RefreshAction } from "./RefreshButton";

// Page title block: sticky under the app header (static at <=780px), optional back
// button, 44px gradient icon tile, eyebrow, title, description (2 lines max, full text on
// hover); `meta`, the `refresh` button and `actions` on the right.
export function PageHeader({
  icon: TileIcon,
  eyebrow,
  title,
  description,
  meta,
  refresh,
  actions,
  back,
}: {
  icon: Icon;
  eyebrow?: string;
  title: string;
  description?: ReactNode;
  meta?: ReactNode;
  /** Reloads only this page's data (sits right after `meta`, e.g. next to "Updated 10:42:05"). */
  refresh?: RefreshAction;
  actions?: ReactNode;
  back?: { label: string; onClick: () => void };
}) {
  return (
    <header className="ui-page-header">
      {back && (
        <IconButton label={back.label} onClick={back.onClick} className="ui-page-header-back">
          <IconArrowLeft size={20} stroke={1.75} aria-hidden="true" />
        </IconButton>
      )}
      <span className="ui-tile" aria-hidden="true">
        <TileIcon size={22} stroke={1.75} />
      </span>
      <div className="ui-page-header-text">
        {eyebrow && <span className="ui-page-header-eyebrow">{eyebrow}</span>}
        <h1 className="ui-page-header-title">{title}</h1>
        {description && (
          <p className="ui-page-header-description" title={typeof description === "string" ? description : undefined}>
            {description}
          </p>
        )}
      </div>
      {(meta || refresh || actions) && (
        <div className="ui-page-header-aside">
          {meta}
          {refresh && <RefreshButton {...refresh} />}
          {actions}
        </div>
      )}
    </header>
  );
}

// The padded column under the PageHeader; blocks inside are 14px apart.
export function PageBody({ children }: { children: ReactNode }) {
  return <div className="ui-page-body">{children}</div>;
}
