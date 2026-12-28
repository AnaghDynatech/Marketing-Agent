import { Button } from "@mantine/core";
import { IconCheck, IconExternalLink } from "@tabler/icons-react";
import * as api from "../api";
import { formatDateTime, formatRelative } from "../lib/format";
import { stageLabel } from "../lib/status";
import { PostVersionDialog } from "./PostVersionDialog";

// The version a review is about, in a dialog. On the Approvals page the reviewer reads it (the same view as the post
// page) and approves or sends it back from here, without leaving the page. The chat's pending requests card uses it too;
// without those two actions (for someone else's review) it only shows the version.

/** What the dialog needs to know of a review. */
export type ReviewedVersion = Pick<
  api.ApprovalRequestItem,
  "id" | "post_id" | "version_number" | "platform" | "topic_name" | "stage" | "requested_by" | "requested_at"
> & { approve_blocked?: string | null };

export function ReviewVersionDialog<R extends ReviewedVersion>({
  request,
  opened,
  waiting = true,
  onClose,
  onApprove,
  onRequestChanges,
}: {
  /** The review to show. The page keeps the last one, so the content stays while the dialog closes. */
  request: R | null;
  opened: boolean;
  /** False once it was reviewed (or withdrawn) since the list was read. */
  waiting?: boolean;
  onClose: () => void;
  /** Both left out: the dialog only shows the version. */
  onApprove?: (request: R) => void;
  onRequestChanges?: (request: R) => void;
}) {
  const r = request;
  return (
    <PostVersionDialog
      shown={
        r && {
          key: String(r.id),
          postId: r.post_id,
          versionNumber: r.version_number,
          platform: r.platform,
        }
      }
      opened={opened}
      onClose={onClose}
      title={r ? `${r.topic_name ?? "(topic removed)"} V${r.version_number}` : ""}
      lede={
        r && (
          <>
            Version {r.version_number}
            {r.platform ? ` for ${r.platform}` : ""}, submitted by {r.requested_by}{" "}
            <span title={formatDateTime(r.requested_at)}>{formatRelative(r.requested_at)}</span>.{" "}
            {waiting ? `Waiting for the ${stageLabel(r.stage)} review.` : "It is no longer waiting for a review."}
          </>
        )
      }
      footer={
        r && (
          <>
            {onApprove && r.approve_blocked && <p className="ui-dialog-footer-note">{r.approve_blocked}</p>}
            <Button
              component="a"
              href={`/content/posts/${r.post_id}`}
              target="_blank"
              rel="noopener"
              variant="default"
              leftSection={<IconExternalLink size={18} stroke={1.75} aria-hidden="true" />}
            >
              Open the post
              <span className="sr-only"> (opens in a new tab)</span>
            </Button>
            {onRequestChanges && (
              <Button variant="default" onClick={() => onRequestChanges(r)}>
                Request changes
              </Button>
            )}
            {onApprove && (
              <Button
                leftSection={<IconCheck size={18} stroke={1.75} aria-hidden="true" />}
                disabled={!!r.approve_blocked}
                onClick={() => onApprove(r)}
              >
                Approve
              </Button>
            )}
          </>
        )
      }
    />
  );
}
