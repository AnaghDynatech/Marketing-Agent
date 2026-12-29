import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@mantine/core";
import {
  IconArrowRight,
  IconBrandLinkedin,
  IconBrandYoutube,
  IconCalendarEvent,
  IconChevronDown,
  IconLinkOff,
  IconMovie,
  IconPlayerPlay,
  IconPlayerPlayFilled,
  IconRefresh,
} from "@tabler/icons-react";
import type { AssistantFoundVideo, AssistantVideosCard, SavedVideo, VideoItem } from "../../api";
import { formatDate, formatDateTime, formatDuration } from "../../lib/format";
import { couldNotPost, isPostableVideo, plural, savedDetails } from "../../lib/savedVideos";
import { videoStatusValue } from "../../lib/status";
import type { ChatVideos } from "../../lib/useChatVideos";
import { SaveVideoCell } from "../SaveVideoCell";
import { Disclosure } from "../ui/Disclosure";
import { IconButton } from "../ui/IconButton";
import { LeftOutLine } from "../ui/ListNotice";
import { StatusChip } from "../ui/StatusChip";
import { VideoPoster } from "../VideoPoster";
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

// Where a saved video stands: its status first (what went wrong or is under way takes its place), then its time.
function VideoState({ saved }: { saved: SavedVideo }) {
  const attempt = saved.review_stage === "posted" ? null : saved.publish_attempt;
  const refused = couldNotPost(saved);
  let details = savedDetails(saved);
  if (saved.review_stage === "posted") {
    details = [formatDateTime(saved.posted_at), saved.posted_by && `by ${saved.posted_by}`].filter(Boolean).join(" ");
  } else if (saved.review_stage === "scheduled" && saved.scheduled_for) {
    details = formatDateTime(saved.scheduled_for);
  }
  return (
    <>
      <div className="ui-found-state">
        {attempt?.state === "Sending" ? (
          <StatusChip tone="info" label="Publishing…" />
        ) : attempt?.state === "Unknown" ? (
          <StatusChip tone="warning" label="Check LinkedIn" />
        ) : refused ? (
          <StatusChip tone="danger" label="Couldn't post" />
        ) : (
          <StatusChip kind="video" value={videoStatusValue(saved)} />
        )}
        {details && <span>{details}</span>}
      </div>
      {refused && attempt?.message && (
        <p className="ui-found-problem" title={attempt.message}>
          {attempt.message}
        </p>
      )}
    </>
  );
}

// What can be done with a saved video now, in words: Preview, Post and Schedule once the Director approved it, or the
// post on LinkedIn once it is there.
function SavedActions({ video, saved, videos }: { video: VideoItem; saved: SavedVideo; videos: ChatVideos }) {
  const posted = saved.review_stage === "posted";
  const attempt = saved.publish_attempt?.state;
  const removeLabel = saved.removable_on_linkedin ? "Remove from LinkedIn" : "Move back to Ready to post";
  return (
    <>
      <Button
        variant="default"
        size="sm"
        leftSection={<IconPlayerPlay size={16} stroke={1.75} aria-hidden="true" />}
        onClick={() => videos.onPreview(video)}
        aria-label={`Preview “${video.title}”`}
      >
        Preview
      </Button>
      {isPostableVideo(saved) && (
        <Button
          variant="default"
          size="sm"
          leftSection={<IconBrandLinkedin size={16} stroke={1.75} aria-hidden="true" />}
          onClick={() => videos.onPost(video)}
          aria-label={`Post “${video.title}” on LinkedIn`}
        >
          Post
        </Button>
      )}
      {isPostableVideo(saved) && attempt !== "Sending" && attempt !== "Unknown" && (
        <Button
          variant="default"
          size="sm"
          leftSection={<IconCalendarEvent size={16} stroke={1.75} aria-hidden="true" />}
          onClick={() => videos.onSchedule(video)}
          aria-label={`${saved.scheduled_for ? "Change the time of" : "Schedule"} “${video.title}”`}
        >
          {saved.scheduled_for ? "Change time" : "Schedule"}
        </Button>
      )}
      {posted && saved.post_url && (
        <Button
          component="a"
          href={saved.post_url}
          target="_blank"
          rel="noreferrer"
          variant="default"
          size="sm"
          leftSection={<IconBrandLinkedin size={16} stroke={1.75} aria-hidden="true" />}
        >
          View post
          <span className="sr-only"> of {video.title} (opens in a new tab)</span>
        </Button>
      )}
      {posted && videos.onRemove && (
        <IconButton danger label={removeLabel} aria-label={`${removeLabel}: “${video.title}”`} onClick={() => videos.onRemove?.(video)}>
          <IconLinkOff size={18} stroke={1.75} aria-hidden="true" />
        </IconButton>
      )}
    </>
  );
}

// A still of the video with its length: a click opens the preview. A plain tile until the video is saved.
function VideoStill({ video: v, videos }: { video: AssistantFoundVideo; videos: ChatVideos }) {
  const now = videos.byId.get(v.id);
  const length = v.duration_seconds !== null && (
    <span className="ui-saved-badge ui-found-still-length">{formatDuration(v.duration_seconds)}</span>
  );
  if (now?.saved?.status === "ready") {
    return (
      <button
        type="button"
        className="ui-saved-poster ui-found-still"
        onClick={() => videos.onPreview(now)}
        aria-label={`Preview “${v.title}”`}
      >
        <VideoPoster url={now.saved.poster_url} />
        <span className="ui-saved-play" aria-hidden="true">
          <IconPlayerPlayFilled size={14} />
        </span>
        {length}
      </button>
    );
  }
  if (!now && !videos.loaded && !videos.failed) return <span className="ui-sk ui-found-still" aria-hidden="true" />;
  return (
    <span className="ui-found-still" data-empty="" aria-hidden="true">
      <IconMovie size={24} stroke={1.5} />
      {length}
    </span>
  );
}

function VideoRow({
  video: v,
  rank,
  still,
  videos,
  onWriteCaption,
  busy,
}: {
  video: AssistantFoundVideo;
  rank: number;
  /** Shows a still of the video in place of its number. */
  still: boolean;
  videos: ChatVideos;
  onWriteCaption: () => void;
  busy: boolean;
}) {
  const [open, setOpen] = useState(false);
  const captionId = useId();
  const now = videos.byId.get(v.id);
  const saved = now?.saved?.status === "ready" ? now.saved : null;
  return (
    <li className="ui-found-row ui-found-video" data-still={still || undefined}>
      {still ? (
        <VideoStill video={v} videos={videos} />
      ) : (
        <span className="ui-found-rank" aria-hidden="true">
          {rank}
        </span>
      )}
      <div className="ui-found-text">
        <a className="ui-found-name ui-found-clamp" href={v.url} target="_blank" rel="noreferrer" title={v.title}>
          {v.title}
          <span className="sr-only"> (opens YouTube in a new tab)</span>
        </a>
        <div className="ui-found-meta">
          <span>{v.channel}</span>
          {!still && v.duration_seconds !== null && <span>{formatDuration(v.duration_seconds)}</span>}
          {v.published_at && <span>Uploaded {formatDate(v.published_at)}</span>}
        </div>
        {saved && <VideoState saved={saved} />}
      </div>
      <div className="ui-found-action">
        {now && saved ? <SavedActions video={now} saved={saved} videos={videos} /> : <VideoAction video={v} videos={videos} />}
        {now && (
          <Button
            variant="subtle"
            size="sm"
            className="ui-found-caption-toggle"
            aria-label={`${open ? "Hide" : "Show"} the caption of “${v.title}”`}
            aria-expanded={open}
            aria-controls={open ? captionId : undefined}
            rightSection={<IconChevronDown size={16} stroke={1.75} aria-hidden="true" />}
            onClick={() => setOpen((o) => !o)}
          >
            Caption
          </Button>
        )}
      </div>
      {open && now && <VideoRowCaption id={captionId} video={now} videos={videos} onWrite={onWriteCaption} busy={busy} />}
    </li>
  );
}

// The videos a Video Agent run kept, the ones the Assistant is saving, or the ones the person asked to see (the last two
// with a still of each), in the chat. Every row reads the same way: the title (opens YouTube), where it is from, where it
// stands now, then what can be done with it. Caption opens the video's caption under the row, with Send for approval.
// Under them, the videos the run left out and why.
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
  const listed = card.made === "listed";
  const count = card.videos.length;
  const allSaved = saving || (listed && card.all_saved === true);
  const heading = saving
    ? `Saved for posting: ${plural(count, "video", "videos")}`
    : listed
      ? plural(card.total ?? count, allSaved ? "saved video" : "video", allSaved ? "saved videos" : "videos")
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
            {saving
              ? "Preview a saved video to write its caption"
              : listed
                ? "Press Preview to watch a saved video and see its caption"
                : `Video Agent · ${card.industry}`}
          </span>
          <h3 className="ui-found-title">{heading}</h3>
        </div>
        <Button
          component={Link}
          to={allSaved ? "/saved-videos" : "/videos"}
          variant="default"
          size="compact-sm"
          rightSection={<IconArrowRight size={14} stroke={1.75} aria-hidden="true" />}
        >
          {allSaved ? "Saved videos" : "Video Agent page"}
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
              still={saving || listed}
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
