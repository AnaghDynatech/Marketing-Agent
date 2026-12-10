import { Link } from "react-router-dom";
import { IconArrowRight } from "@tabler/icons-react";
import type { ContentPlatformDetail, ReviewEntry } from "../api";
import { formatDateTime } from "../lib/format";
import { APPROVED_STATUSES, stageLabel } from "../lib/status";
import { Notice } from "./ui/Notice";
import { Disclosure } from "./ui/Disclosure";
import { StatusChip } from "./ui/StatusChip";

// Where a post is in the review, in plain sentences: which versions are being reviewed by whom, and the full
// history of reviews for this platform. Each version is reviewed on its own; a version that was sent back shows the
// reviewer's comment on its own card.

function describeEntry(r: ReviewEntry): string {
  if (r.status === "pending") return `Waiting for ${stageLabel(r.stage)} review`;
  const who = r.reviewed_by ?? "A reviewer";
  return r.status === "approved"
    ? `${stageLabel(r.stage)} approved by ${who}`
    : `${stageLabel(r.stage)} sent it back (${who})`;
}

function submitted(r: ReviewEntry): string {
  return `submitted${r.requested_by ? ` by ${r.requested_by}` : ""} ${formatDateTime(r.requested_at)}`;
}

export function ReviewPanel({ platform }: { platform: ContentPlatformDetail }) {
  const { status, reviews } = platform;
  const pending = reviews.filter((r) => r.status === "pending").sort((a, b) => a.version_number - b.version_number);
  const isApproved = (APPROVED_STATUSES as readonly string[]).includes(status);

  return (
    <div className="ui-review-panel">
      {pending.length === 1 && (
        <Notice tone="info" title={`Version ${pending[0].version_number} is with ${stageLabel(pending[0].stage)} for review`}>
          It was {submitted(pending[0])}.{" "}
          {pending[0].stage === "marketing"
            ? "Marketing reviews it first, then the Director."
            : "Marketing approved it; the Director gives the final approval."}
        </Notice>
      )}
      {pending.length > 1 && (
        <Notice
          tone="info"
          title={`${pending.length} versions are in review`}
          details={
            <ul className="ui-notice-list">
              {pending.map((r) => (
                <li key={r.id}>
                  <strong>Version {r.version_number}</strong> is with {stageLabel(r.stage)}, {submitted(r)}.
                </li>
              ))}
            </ul>
          }
        >
          Each version is reviewed on its own: Marketing first, then the Director.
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
