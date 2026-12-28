import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@mantine/core";
import { IconArrowRight, IconBrandYoutube, IconRefresh, IconTextCaption } from "@tabler/icons-react";
import type { AssistantFoundVideo, AssistantVideosCard } from "../../api";
import { formatDate, formatDuration } from "../../lib/format";
import { plural } from "../../lib/savedVideos";
import type { ChatVideos } from "../../lib/useChatVideos";
import { SaveVideoCell } from "../SaveVideoCell";
import { Disclosure } from "../ui/Disclosure";
import { IconButton } from "../ui/IconButton";
import { LeftOutLine } from "../ui/ListNotice";
import { VideoRowCaption } from "./VideoRowCaption";

// Where the video is now: Save, its progress, Preview, Post or Posted, as on the Video Agent page, and Schedule.
export function VideoAction({ video, videos }: { video: AssistantFoundVideo; videos: ChatVideos }) {
  const now = videos.byId.get(video.id);
  if (now) {
    return (
      <SaveVideoCell
        video={now}
        starting={videos.startingIds.has(video.id)}
        onSave={() => videos.onSave(now)}
        onPreview={() => videos.onPreview(now)}
        onPost={() => videos.onPost(now)}
        onSchedule={() => videos.onSchedule(now)}
        onRemove={videos.onRemove && (() => videos.onRemove?.(now))}
      />
    );
  }
  if (videos.failed) {
    return (
      <Button
        variant="default"
        size="sm"
        leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />}
        onClick={videos.onRetry}
        aria-label={`Couldn't read whether “${video.title}” is saved. Try again`}
        title="Couldn't read whether it is saved"
      >
        Try again
      </Button>
    );
  }
  if (videos.loaded) return <span className="ui-videos-save-meta">No longer kept</span>;
  return (
    <span className="ui-sk ui-sk-text" aria-hidden="true">
      Save the video
    </span>
  );
}

function VideoRow({
  video: v,
  rank,
  videos,
  onWriteCaption,
  busy,
}: {
  video: AssistantFoundVideo;
  rank: number;
  videos: ChatVideos;
  onWriteCaption: () => void;
  busy: boolean;
}) {
  const [open, setOpen] = useState(false);
  const captionId = useId();
  const now = videos.byId.get(v.id);
  return (
    <li className="ui-found-row">
      <span className="ui-found-rank" aria-hidden="true">
        {rank}
      </span>
      <div className="ui-found-text">
        <a className="ui-found-name" href={v.url} target="_blank" rel="noreferrer">
          {v.title}
          <span className="sr-only"> (opens YouTube in a new tab)</span>
        </a>
        <div className="ui-found-meta">
          <span>{v.channel}</span>
          {v.duration_seconds !== null && <span>{formatDuration(v.duration_seconds)}</span>}
          {v.published_at && <span>Uploaded {formatDate(v.published_at)}</span>}
        </div>
      </div>
      <div className="ui-found-action">
        {now && (
          <IconButton
            label={open ? "Hide caption" : "Show caption"}
            aria-label={`${open ? "Hide" : "Show"} the caption of ${v.title}`}
            aria-expanded={open}
            aria-controls={open ? captionId : undefined}
            className="ui-found-caption-toggle"
            onClick={() => setOpen((o) => !o)}
          >
            <IconTextCaption size={18} stroke={1.75} aria-hidden="true" />
          </IconButton>
        )}
        <VideoAction video={v} videos={videos} />
      </div>
      {open && now && <VideoRowCaption id={captionId} video={now} videos={videos} onWrite={onWriteCaption} busy={busy} />}
    </li>
  );
}

// The videos a Video Agent run kept, or the ones the Assistant is saving, in the chat: each opens on YouTube and can be
// saved, previewed (with its LinkedIn caption to write and send for approval) and, once approved, posted or scheduled here; the
// caption icon shows its caption under the row, with Send for approval. Under them, the videos the run left out and why.
export function VideosCard({
  card,
  videos,
  onWriteCaption,
  busy,
}: {
  card: AssistantVideosCard;
  videos: ChatVideos;
  /** Asks the Assistant to write the video's caption. */
  onWriteCaption: (videoId: number) => void;
  /** A reply is being written: nothing can be sent now. */
  busy: boolean;
}) {
  const saving = card.made === "saved";
  const count = card.videos.length;
  const heading = saving
    ? `Saved for posting: ${plural(count, "video", "videos")}`
    : count
      ? `Found ${plural(count, "new video", "new videos")}`
      : "No video kept";
  return (
    <section className="ui-found" aria-label={heading}>
      <header className="ui-found-head">
        <span className="ui-tile" data-size="sm" aria-hidden="true">
          <IconBrandYoutube size={16} stroke={1.75} />
        </span>
        <div className="ui-found-head-text">
          <span className="ui-found-eyebrow">
            {saving ? "Preview a saved video to write its caption" : `Video Agent · ${card.industry}`}
          </span>
          <h3 className="ui-found-title">{heading}</h3>
        </div>
        <Button
          component={Link}
          to={saving ? "/saved-videos" : "/videos"}
          variant="default"
          size="compact-sm"
          rightSection={<IconArrowRight size={14} stroke={1.75} aria-hidden="true" />}
        >
          {saving ? "Saved videos" : "Video Agent page"}
        </Button>
      </header>
      {card.notes.length > 0 && (
        <ul className="ui-found-notes">
          {card.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
      {count > 0 && (
        <ol className="ui-found-list">
          {card.videos.map((v, i) => (
            <VideoRow
              key={v.id}
              video={v}
              rank={i + 1}
              videos={videos}
              onWriteCaption={() => onWriteCaption(v.id)}
              busy={busy}
            />
          ))}
        </ol>
      )}
      {card.left_out.length > 0 && (
        <div className="ui-found-left-out">
          <Disclosure title={`${plural(card.left_out.length, "video", "videos")} left out, and why`}>
            <ul>
              {card.left_out.map((x) => (
                <li key={x.url}>
                  <LeftOutLine title={x.title} url={x.url} reason={x.reason} />
                </li>
              ))}
            </ul>
          </Disclosure>
        </div>
      )}
    </section>
  );
}
