import { Button } from "@mantine/core";
import { IconBrandLinkedin, IconDownload, IconPlayerPlay, IconRefresh } from "@tabler/icons-react";
import type * as api from "../api";
import { formatDate, formatDateTime } from "../lib/format";
import { STARTING, WAITING, isPostableVideo, savedDetails } from "../lib/savedVideos";
import { videoStatusValue } from "../lib/status";
import { SavingProgress } from "./SavingProgress";
import { ExternalLink } from "./ui/ExternalLink";
import { StatusChip } from "./ui/StatusChip";

// Save starts a background download in the highest resolution -> Saving with its progress -> Preview (plays it here,
// with its LinkedIn caption to write and send for approval) and its review stage -> Post (once the Director approved
// the caption) -> Posted. A failed save says why and offers Try again. On the Video Agent page and in the chat's card.
export function SaveVideoCell({
  video,
  starting,
  onSave,
  onPreview,
  onPost,
}: {
  video: api.VideoItem;
  /** The Save request itself is on its way. */
  starting: boolean;
  onSave: () => void;
  onPreview: () => void;
  onPost: () => void;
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
      </div>
      <span className="ui-videos-save-meta">
        {saved.review_stage === "scheduled" && saved.scheduled_for
          ? `Scheduled for ${formatDateTime(saved.scheduled_for)}`
          : `Saved · ${savedDetails(saved)}`}
      </span>
    </div>
  );
}
