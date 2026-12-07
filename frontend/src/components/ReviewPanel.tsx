import { Link } from "react-router-dom";
import { IconArrowRight } from "@tabler/icons-react";
import type { ContentPlatformDetail, ReviewEntry } from "../api";
import { formatDateTime } from "../lib/format";
import { APPROVED_STATUSES, stageLabel } from "../lib/status";
import { Notice } from "./ui/Notice";
import { Disclosure } from "./ui/Disclosure";
import { StatusChip } from "./ui/StatusChip";

// Where a post is in the review, in plain sentences: what is being asked of whom, the comment a reviewer
// left when they sent it back, and the full history of reviews for this platform.

function describeEntry(r: ReviewEntry): string {
  if (r.status === "pending") return `Waiting for ${stageLabel(r.stage)} review`;
  const who = r.reviewed_by ?? "A reviewer";
  return r.status === "approved"
    ? `${stageLabel(r.stage)} approved by ${who}`
    : `${stageLabel(r.stage)} sent it back (${who})`;
}

export function ReviewPanel({ platform }: { platform: ContentPlatformDetail }) {
  const { status, reviews, pending_stage: pendingStage } = platform;
  const lastRejected = [...reviews].reverse().find((r) => r.status === "rejected");
  const pending = reviews.find((r) => r.status === "pending");
  const isApproved = (APPROVED_STATUSES as readonly string[]).includes(status);

  return (
    <div className="ui-review-panel">
      {platform.changes_requested && lastRejected && (
        <Notice tone="warning" title="Changes requested">
          {lastRejected.reviewed_by ?? "A reviewer"} ({stageLabel(lastRejected.stage)}) sent this back
          {lastRejected.comment ? <>: “{lastRejected.comment}”</> : "."} Edit a version or choose another, then submit
          it again.
        </Notice>
      )}

      {pendingStage && pending && (
        <Notice tone="info" title={`With ${stageLabel(pendingStage)} for review`}>
          Version {pending.version_number} was submitted{pending.requested_by ? ` by ${pending.requested_by}` : ""}{" "}
          {formatDateTime(pending.requested_at)}.{" "}
          {pendingStage === "marketing"
            ? "Marketing reviews it first, then the Director."
            : "Marketing approved it; the Director gives the final approval."}
        </Notice>
      )}

      {isApproved && (
        <Notice
          tone="success"
          title={status === "Posted" ? "Posted" : status === "Scheduled" ? "Approved and scheduled" : "Approved by the Director"}
          action={
            <Link to="/approved" className="ui-link" data-size="sm">
              Open on the Approved page
              <IconArrowRight size={14} stroke={1.75} aria-hidden="true" />
            </Link>
          }
        >
          {status === "Ready to post"
            ? "Anyone can post it now or schedule it."
            : status === "Scheduled"
              ? `Scheduled for ${formatDateTime(platform.scheduled_for)}${platform.scheduled_by ? ` by ${platform.scheduled_by}` : ""}.`
              : `Posted ${formatDateTime(platform.posted_at)}${platform.posted_by ? ` by ${platform.posted_by}` : ""}.`}
        </Notice>
      )}

      {reviews.length > 0 && (
        <Disclosure title="Review history" meta={`${reviews.length} ${reviews.length === 1 ? "step" : "steps"}`}>
          <ol className="ui-review-list">
            {[...reviews].reverse().map((r) => (
              <li key={r.id} className="ui-review-item">
                <div className="ui-review-head">
                  <StatusChip kind="approval" value={r.status} />
                  <span className="ui-review-what">{describeEntry(r)}</span>
                  <span className="ui-review-version">Version {r.version_number}</span>
                </div>
                <p className="ui-review-meta">
                  Submitted{r.requested_by ? ` by ${r.requested_by}` : ""} {formatDateTime(r.requested_at)}
                  {r.reviewed_at ? ` · reviewed ${formatDateTime(r.reviewed_at)}` : ""}
                </p>
                {r.comment && <p className="ui-review-comment">“{r.comment}”</p>}
              </li>
            ))}
          </ol>
        </Disclosure>
      )}
    </div>
  );
}
