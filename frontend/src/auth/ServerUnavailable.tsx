import { Button } from "@mantine/core";
import { IconAlertCircle, IconRefresh } from "@tabler/icons-react";

// Shown by ProtectedRoute when the signed-in user's account couldn't be
// loaded because the server is slow or unreachable. The user stays signed in.
export default function ServerUnavailable({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="ui-centered-state">
      <div className="ui-notice" data-tone="error" role="alert">
        <IconAlertCircle className="ui-notice-icon" size={18} aria-hidden="true" />
        <p className="ui-notice-message">{message}</p>
        <Button size="sm" leftSection={<IconRefresh size={16} aria-hidden="true" />} onClick={onRetry}>
          Retry
        </Button>
      </div>
    </div>
  );
}
