import {
  IconAlertCircle,
  IconAlertTriangle,
  IconCircleCheck,
  IconProgress,
  type Icon,
} from "@tabler/icons-react";
import { getStatus, type StatusKind, type Tone } from "../../lib/status";

const TONE_ICON: Record<Tone, Icon | null> = {
  success: IconCircleCheck,
  warning: IconAlertTriangle,
  danger: IconAlertCircle,
  info: IconProgress,
  neutral: null,
};

type Props =
  | { kind: StatusKind; value: string | null | undefined; tone?: never; label?: never; withIcon?: boolean }
  | { tone: Tone; label: string; kind?: never; value?: never; withIcon?: boolean };

// Every status in the app: label always shown, colour by meaning (lib/status.ts).
export function StatusChip(props: Props) {
  const { tone, label } =
    props.kind !== undefined ? getStatus(props.kind, props.value) : { tone: props.tone, label: props.label };
  const ToneIcon = props.withIcon === false ? null : TONE_ICON[tone];
  return (
    <span className="ui-status-chip" data-tone={tone}>
      {ToneIcon && <ToneIcon size={14} stroke={1.75} aria-hidden="true" />}
      {label}
    </span>
  );
}
