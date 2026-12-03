import type { ReactNode } from "react";
import { IconAlertCircle, IconAlertTriangle, IconCircleCheck, IconInfoCircle, type Icon } from "@tabler/icons-react";

export type NoticeTone = "info" | "success" | "warning" | "error";

const TONE_ICON: Record<NoticeTone, Icon> = {
  info: IconInfoCircle,
  success: IconCircleCheck,
  warning: IconAlertTriangle,
  error: IconAlertCircle,
};

// Inline message: icon, message (optional title), one optional action on the right,
// optional details below. Errors are announced (role=alert), the rest politely (role=status).
export function Notice({
  tone = "info",
  title,
  children,
  action,
  details,
  id,
}: {
  tone?: NoticeTone;
  title?: string;
  children: ReactNode;
  action?: ReactNode;
  details?: ReactNode;
  id?: string;
}) {
  const ToneIcon = TONE_ICON[tone];
  return (
    <div
      className="ui-notice"
      data-tone={tone}
      data-layout="stack"
      role={tone === "error" ? "alert" : "status"}
      id={id}
    >
      <div className="ui-notice-row">
        <ToneIcon className="ui-notice-icon" size={18} stroke={1.75} aria-hidden="true" />
        <div className="ui-notice-message">
          {title && <strong className="ui-notice-title">{title}</strong>}
          {children}
        </div>
        {action && <div className="ui-notice-action">{action}</div>}
      </div>
      {details}
    </div>
  );
}
