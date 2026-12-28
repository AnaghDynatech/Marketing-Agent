import { useState } from "react";
import { Button } from "@mantine/core";
import {
  IconBrandLinkedin,
  IconCalendarEvent,
  IconExternalLink,
  IconEye,
  IconFileText,
  IconLinkOff,
} from "@tabler/icons-react";
import type { AssistantListedPost, AssistantPostListCard } from "../../api";
import { formatDateTime } from "../../lib/format";
import { plural } from "../../lib/savedVideos";
import { APPROVED_STATUSES } from "../../lib/status";
import type { ApprovedPosts } from "../../lib/useApprovedPosts";
import { PostVersionDialog } from "../PostVersionDialog";
import { IconButton } from "../ui/IconButton";
import { StatusChip } from "../ui/StatusChip";
import type { PostRequests } from "./usePostRequests";

const PLATFORM = "LinkedIn";

/** A listed post with where it is now, and what can be done with it. */
interface PostNow extends AssistantListedPost {
  /** It was approved when the card was made, and isn't any more (or was deleted). */
  gone: boolean;
  /** The app's last try at posting it isn't settled: it is being posted, or LinkedIn didn't confirm it. */
  tried: "Sending" | "Unknown" | null;
  postable: boolean;
  removable: boolean;
}

const isApproved = (status: string) => (APPROVED_STATUSES as readonly string[]).includes(status);

function postNow(post: AssistantListedPost, approved: ApprovedPosts): PostNow {
  const now = approved?.get(post.post_id);
  const at = now
    ? {
        ...post,
        status: now.status,
        version_number: now.version_number,
        scheduled_for: now.scheduled_for,
        posted_at: now.posted_at,
        post_url: now.post_url,
      }
    : post;
  const gone = approved !== null && !now && isApproved(post.status);
  const state = at.status === "Posted" ? null : now?.publish_attempt?.state;
  const tried = state === "Sending" || state === "Unknown" ? state : null;
  return {
    ...at,
    gone,
    tried,
    postable: !gone && tried === null && (at.status === "Ready to post" || at.status === "Scheduled"),
    // One posted by hand can't be deleted by the app: the Approved page's Move back is for that.
    removable: !gone && at.status === "Posted" && (now?.removable_on_linkedin ?? false),
  };
}

function whereItIs(post: PostNow): string {
  if (post.gone) return "It is no longer approved, or it was deleted.";
  if (post.tried === "Sending") return "The app is posting it on LinkedIn right now.";
  if (post.tried === "Unknown")
    return "LinkedIn didn't confirm the last try. Look on LinkedIn, then press Post on the Approved page.";
  if (post.status === "Posted") return `On LinkedIn since ${formatDateTime(post.posted_at)}.`;
  if (post.status === "Scheduled") return `Scheduled for ${formatDateTime(post.scheduled_for)}.`;
  if (post.status === "Ready to post") return "Approved by the Director, and not on LinkedIn yet.";
  return `It is in ${post.status}.`;
}

function PostRow({ post, requests, onPreview }: { post: PostNow; requests: PostRequests; onPreview: () => void }) {
  return (
    <li className="ui-found-row">
      <span className="ui-found-rank" aria-hidden="true">
        <IconFileText size={18} stroke={1.75} />
      </span>
      <div className="ui-found-text">
        <button type="button" className="ui-found-name" onClick={onPreview}>
          {post.title}
        </button>
        {post.caption && <p className="ui-found-brief ui-found-clamp">{post.caption}</p>}
        <div className="ui-found-meta">
          {post.gone ? (
            <StatusChip tone="neutral" label="No longer approved" />
          ) : (
            <StatusChip kind="post" value={post.status} />
          )}
          {post.tried === "Sending" && <StatusChip tone="info" label="Publishing…" />}
          {post.tried === "Unknown" && <StatusChip tone="warning" label="Check LinkedIn" />}
          <span>Post {post.post_id}</span>
          {post.status === "Scheduled" && post.scheduled_for && <span>{formatDateTime(post.scheduled_for)}</span>}
          {post.status === "Posted" && post.posted_at && <span>{formatDateTime(post.posted_at)}</span>}
        </div>
      </div>
      <div className="ui-found-action">
        {post.postable && (
          <Button
            variant="default"
            size="sm"
            disabled={requests.disabled}
            leftSection={<IconBrandLinkedin size={16} stroke={1.75} aria-hidden="true" />}
            onClick={() => requests.onPublish(post.post_id)}
            aria-label={`Post “${post.title}” on LinkedIn`}
          >
            Post
          </Button>
        )}
        {post.removable && requests.onRemove && (
          <IconButton
            danger
            label="Remove from LinkedIn"
            aria-label={`Remove “${post.title}” from LinkedIn`}
            disabled={requests.disabled}
            onClick={() => requests.onRemove?.(post.post_id)}
          >
            <IconLinkOff size={18} stroke={1.75} aria-hidden="true" />
          </IconButton>
        )}
        <IconButton label="Preview" aria-label={`Preview “${post.title}”`} onClick={onPreview}>
          <IconEye size={18} stroke={1.75} aria-hidden="true" />
        </IconButton>
      </div>
    </li>
  );
}

const EYEBROW: Record<AssistantPostListCard["purpose"], string> = {
  found: "Click a post to see it",
  publish: "Click a post to see it, or press Post",
  schedule: "Click a post to see it and pick its time",
  remove: "Click a post to see it, or remove it from LinkedIn",
};

function heading({ purpose, total }: AssistantPostListCard): string {
  if (purpose === "remove") return `${plural(total, "post", "posts")} on LinkedIn`;
  if (purpose === "found") return plural(total, "post", "posts");
  return plural(total, "approved post", "approved posts");
}

// Posts the person asked to see, or picks one from (to post, schedule or take off LinkedIn). A click opens the post in a
// popup, as it looks on LinkedIn, with what can be done with it now. The buttons ask the Assistant, which shows its
// "Go ahead?" card before anything happens.
export function PostListCard({
  card,
  approved,
  requests,
}: {
  card: AssistantPostListCard;
  approved: ApprovedPosts;
  requests: PostRequests;
}) {
  const [previewing, setPreviewing] = useState<AssistantListedPost | null>(null); // kept while the popup closes
  const [open, setOpen] = useState(false);
  const post = previewing && postNow(previewing, approved);
  const ask = (request: () => void) => {
    setOpen(false);
    request();
  };
  const title = heading(card);
  return (
    <section className="ui-found" aria-label={title}>
      <header className="ui-found-head">
        <span className="ui-tile" data-size="sm" aria-hidden="true">
          <IconFileText size={16} stroke={1.75} />
        </span>
        <div className="ui-found-head-text">
          <span className="ui-found-eyebrow">{EYEBROW[card.purpose]}</span>
          <h3 className="ui-found-title">{title}</h3>
        </div>
      </header>
      {card.total > card.posts.length && (
        <ul className="ui-found-notes">
          <li>
            Showing the newest {card.posts.length} of {card.total}.
          </li>
        </ul>
      )}
      <ol className="ui-found-list">
        {card.posts.map((p) => (
          <PostRow
            key={p.post_id}
            post={postNow(p, approved)}
            requests={requests}
            onPreview={() => {
              setPreviewing(p);
              setOpen(true);
            }}
          />
        ))}
      </ol>
      <PostVersionDialog
        shown={
          post && {
            key: `${post.post_id}:${post.version_number}`,
            postId: post.post_id,
            versionNumber: post.version_number,
            platform: PLATFORM,
          }
        }
        opened={open}
        onClose={() => setOpen(false)}
        title={post?.title ?? ""}
        lede={
          post && (
            <>
              Post {post.post_id}
              {post.version_number === null ? "" : `, version ${post.version_number}`}. {whereItIs(post)}
            </>
          )
        }
        footer={
          post && (
            <>
              <Button
                component="a"
                href={post.post_url ?? `/content/posts/${post.post_id}`}
                target="_blank"
                rel="noreferrer"
                variant="default"
                leftSection={<IconExternalLink size={18} stroke={1.75} aria-hidden="true" />}
              >
                {post.post_url ? "View on LinkedIn" : "Open the post"}
                <span className="sr-only"> (opens in a new tab)</span>
              </Button>
              {post.removable && requests.onRemove && (
                <Button
                  variant="danger"
                  disabled={requests.disabled}
                  leftSection={<IconLinkOff size={18} stroke={1.75} aria-hidden="true" />}
                  onClick={() => ask(() => requests.onRemove?.(post.post_id))}
                >
                  Remove from LinkedIn
                </Button>
              )}
              {post.postable && (
                <>
                  <Button
                    variant="default"
                    disabled={requests.disabled}
                    leftSection={<IconCalendarEvent size={18} stroke={1.75} aria-hidden="true" />}
                    onClick={() => ask(() => requests.onSchedule(post.post_id, post.title))}
                  >
                    {post.status === "Scheduled" ? "Change time" : "Schedule"}
                  </Button>
                  <Button
                    disabled={requests.disabled}
                    leftSection={<IconBrandLinkedin size={18} stroke={1.75} aria-hidden="true" />}
                    onClick={() => ask(() => requests.onPublish(post.post_id))}
                  >
                    Post on LinkedIn
                  </Button>
                </>
              )}
            </>
          )
        }
      />
    </section>
  );
}
