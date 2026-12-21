import { useState, type ReactNode } from "react";
import { Button, Modal } from "@mantine/core";
import { IconRefresh } from "@tabler/icons-react";
import { Notice } from "./ui/Notice";
import { VideoPlayer } from "./ui/VideoPlayer";

// Plays a saved video inside the app, with YouTube-style controls (VideoPlayer). The stage keeps one size (landscape
// videos fill its width, vertical Shorts its height) while the link loads, while the video plays and when it can't, so
// nothing jumps. An optional panel under it (the LinkedIn caption) makes the stage a little lower, so both fit.
export default function VideoPreviewModal({
  opened,
  title,
  src,
  quality,
  loadError,
  details,
  panel,
  actions,
  onRetry,
  onClose,
}: {
  opened: boolean;
  title: string;
  /** The video's link; null while it loads. */
  src: string | null;
  /** The saved quality, such as "1080p", shown in the player's Settings. */
  quality: string | null;
  /** Why the link couldn't be loaded. */
  loadError: string | null;
  /** One line under the video: quality, size, length, channel. */
  details: ReactNode;
  /** Shown under the details, above the footer (the saved video's LinkedIn caption). */
  panel?: ReactNode;
  /** The footer's buttons. */
  actions: ReactNode;
  onRetry: () => void;
  onClose: () => void;
}) {
  let stage;
  if (loadError) {
    stage = (
      <div className="ui-video-stage-message">
        <Notice
          tone="error"
          action={
            <Button variant="default" leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />} onClick={onRetry}>
              Retry
            </Button>
          }
        >
          Couldn't open the video. {loadError}
        </Notice>
      </div>
    );
  } else if (src === null) {
    stage = <div className="ui-sk ui-video-stage-sk" aria-hidden="true" />;
  } else {
    stage = <Playback key={src} src={src} title={title} quality={quality} />;
  }

  return (
    <Modal opened={opened} onClose={onClose} title={title} size={920} centered>
      <div
        className="ui-video-stage"
        data-compact={panel ? true : undefined}
        aria-busy={(src === null && !loadError) || undefined}
      >
        {stage}
      </div>
      <p className="ui-video-preview-details">{details}</p>
      {panel}
      <div className="ui-dialog-footer">{actions}</div>
    </Modal>
  );
}

function Playback({ src, title, quality }: { src: string; title: string; quality: string | null }) {
  const [failed, setFailed] = useState(false);
  if (failed) {
    return (
      <div className="ui-video-stage-message">
        <Notice tone="warning">This browser can't play the video here. Download it to watch it.</Notice>
      </div>
    );
  }
  return <VideoPlayer src={src} title={title} quality={quality} onError={() => setFailed(true)} />;
}
