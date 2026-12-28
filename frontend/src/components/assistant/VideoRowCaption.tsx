import { useEffect, useState } from "react";
import { Button } from "@mantine/core";
import { IconRefresh, IconSparkles } from "@tabler/icons-react";
import * as api from "../../api";
import { useAuth } from "../../auth/AuthContext";
import { MarkedCaption, NotInVideoNotice } from "../NotInVideo";
import type { ChatVideos } from "../../lib/useChatVideos";
import { CopyCaptionButton } from "../ui/CopyCaptionButton";
import { SendVideoButton } from "./SendVideoButton";

// A video's LinkedIn caption, opened under its row in the videos card: the caption as it is now (AI's, edited by hand,
// or the one sent for approval) with Send for approval, or, when there is none yet, a button that has the Assistant write it. Read when it is
// opened, and again whenever the video changes (`video` is a new object then).
export function VideoRowCaption({
  id,
  video,
  videos,
  onWrite,
  busy,
}: {
  id: string;
  video: api.VideoItem;
  videos: ChatVideos;
  onWrite: () => void;
  /** A reply is being written: nothing can be sent now. */
  busy: boolean;
}) {
  const { token } = useAuth();
  const savedId = video.saved?.id ?? null;
  const [read, setRead] = useState<{ text: string | null; marks?: api.NotInVideo[]; failed: boolean } | null>(null);
  const [again, setAgain] = useState(0);
  // While it downloads, the video changes about every second: its caption isn't read again for that.
  const version = video.saved?.status === "saving" ? savedId : video;

  useEffect(() => {
    if (!token || savedId === null) return;
    let cancelled = false;
    api
      .getVideoReview(token, savedId)
      .then((review) => {
        if (!cancelled) setRead({ text: review.caption?.text ?? null, marks: review.caption?.not_in_video, failed: false });
      })
      .catch(() => {
        if (!cancelled) setRead((r) => (r?.text ? r : { text: null, failed: true })); // the one shown stays
      });
    return () => {
      cancelled = true;
    };
  }, [token, savedId, version, again]);

  let body;
  if (savedId !== null && read === null) {
    body = (
      <p className="ui-found-caption-none" aria-busy="true">
        <span className="ui-sk ui-sk-text">Reading the caption of this video, one moment</span>
      </p>
    );
  } else if (read?.failed) {
    body = (
      <div className="ui-found-caption-none" role="alert">
        <span>Couldn't read the caption.</span>
        <Button
          variant="default"
          size="compact-sm"
          leftSection={<IconRefresh size={14} stroke={1.75} aria-hidden="true" />}
          onClick={() => {
            setRead(null);
            setAgain((n) => n + 1);
          }}
        >
          Try again
        </Button>
      </div>
    );
  } else if (read?.text) {
    body = (
      <>
        <div className="ui-video-caption-text" data-copyable="">
          <MarkedCaption text={read.text} marks={read.marks} />
          <CopyCaptionButton value={read.text} label="Copy the caption" />
        </div>
        <NotInVideoNotice text={read.text} marks={read.marks} />
        <SendVideoButton video={video} videos={videos} />
      </>
    );
  } else {
    body = (
      <div className="ui-found-caption-none">
        <span>
          No caption yet. AI can write it from what is said in the video
          {savedId === null ? "; this saves the video too." : "."}
        </span>
        <Button
          variant="default"
          size="compact-sm"
          disabled={busy}
          leftSection={<IconSparkles size={14} stroke={1.75} aria-hidden="true" />}
          onClick={onWrite}
          aria-label={`Write the caption of “${video.title}”`}
        >
          Write caption
        </Button>
      </div>
    );
  }
  return (
    <div className="ui-found-row-caption" id={id} role="region" aria-label={`Caption of ${video.title}`}>
      {body}
    </div>
  );
}
