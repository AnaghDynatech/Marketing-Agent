import type { ReactNode } from "react";
import { Button, Modal } from "@mantine/core";

// Small confirm dialog: title, one sentence, Cancel + confirm. `danger` for destructive actions.
export function ConfirmDialog({
  opened,
  title,
  children,
  confirmLabel,
  onConfirm,
  onClose,
  danger,
  loading,
}: {
  opened: boolean;
  title: string;
  children: ReactNode;
  confirmLabel: string;
  onConfirm: () => void;
  onClose: () => void;
  danger?: boolean;
  loading?: boolean;
}) {
  return (
    <Modal opened={opened} onClose={onClose} title={title} size={480} centered classNames={{ body: "ui-confirm-body" }}>
      <p className="ui-confirm-text">{children}</p>
      <div className="ui-confirm-footer">
        <Button variant="default" onClick={onClose} disabled={loading}>
          Cancel
        </Button>
        <Button variant={danger ? "danger" : "filled"} onClick={onConfirm} loading={loading} data-autofocus>
          {confirmLabel}
        </Button>
      </div>
    </Modal>
  );
}
