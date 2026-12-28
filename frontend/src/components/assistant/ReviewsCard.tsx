import { useMemo, useState } from "react";
import { IconClipboardCheck, IconEye, IconFileText, IconVideo } from "@tabler/icons-react";
import type { AssistantReviewsCard, PendingReview } from "../../api";
import { formatDateTime, formatRelative } from "../../lib/format";
import { plural } from "../../lib/savedVideos";
import type { ChatVideos } from "../../lib/useChatVideos";
import { pendingKey, type PendingReviews } from "../../lib/usePendingReviews";
import { ReviewVersionDialog, type ReviewedVersion } from "../ReviewVersionDialog";
import type { ReviewDecision, ReviewSubject } from "../useReviewDecision";
import { IconButton } from "../ui/IconButton";
import { StatusChip } from "../ui/StatusChip";

const versionOf = (r: PendingReview): ReviewedVersion => ({
  id: r.request_id,
  post_id: r.post_id!,
  version_number: r.version_number!,
  platform: r.platform,
  topic_name: r.title,
  stage: r.stage,
  requested_by: r.requested_by,
  requested_at: r.requested_at,
  approve_blocked: r.approve_blocked,
});

const nameOf = (r: PendingReview) => (r.kind === "post" ? `${r.title} V${r.version_number}` : r.title);

const postSubject = (r: PendingReview): ReviewSubject => ({
  kind: "post",
  id: r.request_id,
  stage: r.stage,
  name: nameOf(r),
  requested_by: r.requested_by,
});

function ReviewRow({
  item,
  pending,
  videos,
  onPreviewPost,
}: {
  item: PendingReview;
  pending: PendingReviews;
  videos: ChatVideos;
  onPreviewPost: (item: PendingReview) => void;
}) {
  // Where it is now, once read: it may have been reviewed since the card was made.
  const now = pending ? pending.get(pendingKey(item)) : item;
  const isPost = item.kind === "post";
  const KindIcon = isPost ? IconFileText : IconVideo;
  const name = nameOf(item);
  const video = item.video_id === null ? undefined : videos.byId.get(item.video_id);
  // The video's file and caption are read with the chat's other videos.
  const canPreview = isPost || video !== undefined;
  const missing = !canPreview && videos.loaded;
  const preview = () => {
    if (isPost) onPreviewPost(now ?? item);
    else if (video) videos.onPreview(video);
  };
  return (
    <li className="ui-found-row">
      <span className="ui-found-rank" aria-hidden="true">
        <KindIcon size={18} stroke={1.75} />
      </span>
      <div className="ui-found-text">
        <button type="button" className="ui-found-name" onClick={preview} disabled={!canPreview}>
          {name}
        </button>
        {item.caption && <p className="ui-found-brief ui-found-clamp">{item.caption}</p>}
        <div className="ui-found-meta">
          {now ? (
            <StatusChip kind="video" value={now.stage === "marketing" ? "marketing_review" : "director_review"} />
          ) : (
            <StatusChip tone="neutral" label="No longer waiting" />
          )}
          <span>{isPost ? `Post ${item.post_id}` : "Video"}</span>
          <span title={formatDateTime(item.requested_at)}>
            Sent by {item.requested_by} {formatRelative(item.requested_at)}
          </span>
        </div>
      </div>
      <div className="ui-found-action">
        <IconButton
          label={missing ? "This video is no longer kept" : "Preview"}
          aria-label={`Preview ${name}`}
          onClick={!canPreview && videos.failed ? videos.onRetry : preview}
          disabled={!canPreview && !videos.failed}
        >
          <IconEye size={18} stroke={1.75} aria-hidden="true" />
        </IconButton>
      </div>
    </li>
  );
}

// The approval requests waiting when the person asked, posts and videos: what waits for their own review (by their
// role) first, then what they sent and someone else reviews. The eye shows the post or video in a popup, where one that
// waits for them can be approved or sent back, as on the approvals pages. One reviewed since then says so.
export function ReviewsCard({
  card,
  pending,
  videos,
  decision,
}: {
  card: AssistantReviewsCard;
  pending: PendingReviews;
  videos: ChatVideos;
  decision: ReviewDecision;
}) {
  const [previewing, setPreviewing] = useState<PendingReview | null>(null); // kept while the popup closes
  const [open, setOpen] = useState(false);
  // Where the previewed post is now: it may have moved on while the popup is open.
  const shown = previewing && (pending?.get(pendingKey(previewing)) ?? previewing);
  const waiting = !previewing || !pending || pending.has(pendingKey(previewing));
  const version = useMemo(() => shown && versionOf(shown), [shown]); // the popup reads the post again when this changes
  const mayDecide = waiting && shown?.for_me === true;
  const mine = card.items.filter((i) => i.for_me);
  const sent = card.items.filter((i) => !i.for_me);
  const heading = plural(card.total, "pending request", "pending requests");
  const groups = [
    { title: "Waiting for your review", items: mine },
    { title: "You sent these", items: sent },
  ].filter((g) => g.items.length > 0);
  return (
    <section className="ui-found" aria-label={heading}>
      <header className="ui-found-head">
        <span className="ui-tile" data-size="sm" aria-hidden="true">
          <IconClipboardCheck size={16} stroke={1.75} />
        </span>
        <div className="ui-found-head-text">
          <span className="ui-found-eyebrow">
            {card.reviewer ? "What your role reviews, and what you sent" : "What you sent for approval"}
          </span>
          <h3 className="ui-found-title">{heading}</h3>
        </div>
      </header>
      {(mine.length > 0 || card.total > card.items.length) && (
        <ul className="ui-found-notes">
          {mine.length > 0 && <li>Open the preview to approve one or request changes.</li>}
          {card.total > card.items.length && (
            <li>
              Showing {card.items.length} of {card.total}.
            </li>
          )}
        </ul>
      )}
      {groups.map((g) => (
        <div key={g.title}>
          <h4 className="ui-found-group">
            {g.title} <span className="ui-found-group-count">{g.items.length}</span>
          </h4>
          <ol className="ui-found-list">
            {g.items.map((item) => (
              <ReviewRow
                key={pendingKey(item)}
                item={item}
                pending={pending}
                videos={videos}
                onPreviewPost={(i) => {
                  setPreviewing(i);
                  setOpen(true);
                }}
              />
            ))}
          </ol>
        </div>
      ))}
      <ReviewVersionDialog
        request={version}
        opened={open}
        waiting={waiting}
        onClose={() => setOpen(false)}
        onApprove={
          mayDecide
            ? () => {
                setOpen(false);
                decision.approve(postSubject(shown));
              }
            : undefined
        }
        onRequestChanges={
          mayDecide
            ? () => {
                setOpen(false);
                decision.requestChanges(postSubject(shown));
              }
            : undefined
        }
      />
    </section>
  );
}
