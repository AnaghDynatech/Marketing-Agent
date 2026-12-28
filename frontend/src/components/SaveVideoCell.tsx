import { Button } from "@mantine/core";
import {
  IconBrandLinkedin,
  IconCalendarEvent,
  IconDownload,
  IconLinkOff,
  IconPlayerPlay,
  IconRefresh,
} from "@tabler/icons-react";
import type * as api from "../api";
import { formatDate, formatDateTime } from "../lib/format";
import { STARTING, WAITING, couldNotPost, isPostableVideo, savedDetails } from "../lib/savedVideos";
import { videoStatusValue } from "../lib/status";
import { SavingProgress } from "./SavingProgress";
import { ExternalLink } from "./ui/ExternalLink";
import { IconButton } from "./ui/IconButton";
import { StatusChip } from "./ui/StatusChip";

// Save starts a background download in the highest resolution -> Saving with its progress -> Preview (plays it here,
// with its LinkedIn caption to write and send for approval) and its review stage -> Post (once the Director approved
// the caption), with Schedule beside it where `onSchedule` is given -> Posted. How the app's last try at posting it is
// going shows under them. A failed save says why and offers Try again. On the Video Agent page and in the chat's card.
export function SaveVideoCell({
  video,
  starting,
  onSave,
  onPreview,
  onPost,
  onSchedule,
  onRemove,
}: {
  video: api.VideoItem;
  /** The Save request itself is on its way. */
  starting: boolean;
  onSave: () => void;
  onPreview: () => void;
  onPost: () => void;
  onSchedule?: () => void;
  /** Remove from LinkedIn (asks first); left out for people who may not. */
  onRemove?: () => void;
}) {
  const saved = video.saved;
  if (starting && (!saved || saved.status === "failed")) {
    return <SavingProgress title={video.title} progress={STARTING} starting />;
  }
  if (!saved || saved.status === "failed") {
    return (
      <div className="ui-videos-save">
        {saved && (
          <>
            <StatusChip tone="danger" label="Couldn't save" />
            {saved.error && (
              <span className="ui-videos-save-error" title={saved.error}>
                {saved.error}
              </span>
            )}
          </>
        )}
        <Button
          variant="default"
          size="sm"
          leftSection={
            saved ? (
              <IconRefresh size={16} stroke={1.75} aria-hidden="true" />
            ) : (
              <IconDownload size={16} stroke={1.75} aria-hidden="true" />
            )
          }
          onClick={onSave}
          aria-label={`${saved ? "Try again to save" : "Save"} “${video.title}”`}
        >
          {saved ? "Try again" : "Save"}
        </Button>
      </div>
    );
  }
  if (saved.status === "saving") {
    return <SavingProgress title={video.title} progress={saved.progress ?? WAITING} />;
  }
  const preview = (
    <Button
      variant="default"
      size="sm"
      leftSection={<IconPlayerPlay size={16} stroke={1.75} aria-hidden="true" />}
      onClick={onPreview}
      aria-label={`Preview “${video.title}”`}
    >
      Preview
    </Button>
  );
  if (saved.review_stage === "posted") {
    return (
      <div className="ui-videos-save">
        <div className="ui-videos-save-actions">
          {preview}
          <StatusChip kind="video" value="posted" />
          {onRemove && (
            <IconButton
              danger
              label={saved.removable_on_linkedin ? "Remove from LinkedIn" : "Move back to Ready to post"}
              aria-label={`${saved.removable_on_linkedin ? "Remove from LinkedIn" : "Move back to Ready to post"}: “${video.title}”`}
              onClick={onRemove}
            >
              <IconLinkOff size={18} stroke={1.75} aria-hidden="true" />
            </IconButton>
          )}
        </div>
        {saved.post_url && (
          <ExternalLink href={saved.post_url} size="sm">
            View post
          </ExternalLink>
        )}
        <span className="ui-videos-save-meta">
          {formatDate(saved.posted_at)}
          {saved.posted_by ? ` by ${saved.posted_by}` : ""}
        </span>
      </div>
    );
  }
  const attempt = saved.publish_attempt;
  return (
    <div className="ui-videos-save">
      <div className="ui-videos-save-actions">
        {preview}
        {isPostableVideo(saved) ? (
          <Button
            variant="default"
            size="sm"
            leftSection={<IconBrandLinkedin size={16} stroke={1.75} aria-hidden="true" />}
            onClick={onPost}
            aria-label={`Post “${video.title}” on LinkedIn`}
          >
            Post
          </Button>
        ) : (
          <StatusChip kind="video" value={videoStatusValue(saved)} />
        )}
        {onSchedule && isPostableVideo(saved) && attempt?.state !== "Sending" && attempt?.state !== "Unknown" && (
          <IconButton
            label={saved.scheduled_for ? "Change the time" : "Schedule"}
            aria-label={`${saved.scheduled_for ? "Change the time of" : "Schedule"} “${video.title}”`}
            onClick={onSchedule}
          >
            <IconCalendarEvent size={18} stroke={1.75} aria-hidden="true" />
          </IconButton>
        )}
      </div>
      {attempt?.state === "Sending" && <StatusChip tone="info" label="Publishing…" />}
      {attempt?.state === "Unknown" && <StatusChip tone="warning" label="Check LinkedIn" />}
      {couldNotPost(saved) && (
        <span title={attempt?.message ?? undefined}>
          <StatusChip tone="danger" label="Couldn't post" />
        </span>
      )}
      <span className="ui-videos-save-meta">
        {saved.review_stage === "scheduled" && saved.scheduled_for
          ? `Scheduled for ${formatDateTime(saved.scheduled_for)}`
          : `Saved · ${savedDetails(saved)}`}
      </span>
    </div>
  );
}
