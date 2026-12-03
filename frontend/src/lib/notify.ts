// Toasts for the whole app, over @mantine/notifications, so no call site
// passes a colour. The tone picks a status token for the 3px bar.
//   notify.success({ title, message })
//   notify.error / warning / info / neutral(...)
//   notify.loading({ id, title, message })            persistent spinner toast
//   notify.update({ id, message })                    progress (still loading)
//   notify.update({ id, tone, title, message, autoClose })   finish a loading toast
// Only keys the caller passes are sent, so an update that leaves out `title`
// keeps the toast's existing title, exactly as notifications.update did.
import type { ReactNode } from "react";
import { notifications, type NotificationData } from "@mantine/notifications";
import type { Tone } from "./status";

export type NotifyTone = Tone;

const TONE_COLOR: Record<NotifyTone, string> = {
  success: "var(--status-success-solid)",
  warning: "var(--status-warning-solid)",
  danger: "var(--status-danger-solid)",
  info: "var(--status-info-solid)",
  neutral: "var(--status-neutral-solid)",
};

interface ToastContent {
  title?: ReactNode;
  message: ReactNode;
  id?: string;
  autoClose?: number | false;
}

interface LoadingContent {
  id: string;
  title?: ReactNode;
  message: ReactNode;
}

interface UpdateContent {
  id: string;
  /** Omit while the job is still running; set it to finish the loading toast. */
  tone?: NotifyTone;
  title?: ReactNode;
  message?: ReactNode;
  autoClose?: number | false;
}

function defined<T extends object>(obj: T): Partial<T> {
  return Object.fromEntries(Object.entries(obj).filter(([, v]) => v !== undefined)) as Partial<T>;
}

function show(tone: NotifyTone, content: ToastContent) {
  return notifications.show({ ...defined(content), message: content.message, color: TONE_COLOR[tone] });
}

export const notify = {
  success: (content: ToastContent) => show("success", content),
  info: (content: ToastContent) => show("info", content),
  warning: (content: ToastContent) => show("warning", content),
  error: (content: ToastContent) => show("danger", content),
  neutral: (content: ToastContent) => show("neutral", content),

  loading: ({ id, title, message }: LoadingContent) =>
    notifications.show({ ...defined({ id, title }), message, loading: true, autoClose: false, withCloseButton: false }),

  // `message` is optional here on purpose: Mantine merges an update into the
  // existing toast, so leaving it out keeps the current message.
  update: ({ id, tone, ...rest }: UpdateContent) =>
    tone
      ? notifications.update({ id, ...defined(rest), loading: false, color: TONE_COLOR[tone] } as NotificationData)
      : notifications.update({ id, ...defined(rest), loading: true } as NotificationData),
};
