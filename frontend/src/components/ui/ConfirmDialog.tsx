import type { ReactNode } from "react";
import { Button, Modal } from "@mantine/core";

// Small confirm dialog: title, one sentence, anything to look at first (details), Cancel + confirm. `danger` for destructive actions.
export function ConfirmDialog({
  opened,
  title,
  children,
  details,
  confirmLabel,
  onConfirm,
  onClose,
  danger,
  loading,
  confirmDisabled,
}: {
  opened: boolean;
  title: string;
  children: ReactNode;
  details?: ReactNode;
  confirmLabel: string;
  onConfirm: () => void;
  onClose: () => void;
  danger?: boolean;
  loading?: boolean;
  /** Nothing to confirm (yet): the details are still loading, or say why it can't be done. */
  confirmDisabled?: boolean;
}) {
  return (
    <Modal opened={opened} onClose={onClose} title={title} size={480} centered classNames={{ body: "ui-confirm-body" }}>
      <p className="ui-confirm-text">{children}</p>
      {details}
      <div className="ui-confirm-footer">
        <Button variant="default" onClick={onClose} disabled={loading}>
          Cancel
        </Button>
        <Button variant={danger ? "danger" : "filled"} onClick={onConfirm} loading={loading} disabled={confirmDisabled} data-autofocus>
          {confirmLabel}
        </Button>
      </div>
    </Modal>
  );
}
