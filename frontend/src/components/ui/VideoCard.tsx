import { IconBrandYoutube } from "@tabler/icons-react";
import type { VideoItem } from "../../api";
import { formatDate } from "../../lib/format";
import { Chip } from "./Chip";
import { ExternalLink } from "./ExternalLink";

// "https://www.youtube.com/watch?v=abc" -> "youtube.com/watch?v=abc"
function displayLink(url: string): string {
  return url.replace(/^https?:\/\/(www\.)?/, "");
}

// Says where the summary came from when it is not the subtitles, and why there is none.
function summaryNote(video: VideoItem): string | null {
  const failed = video.transcript_status === "failed";
  if (video.summary && video.summary_basis === "description") {
    return failed
      ? "Written from the YouTube description: the subtitles couldn't be read this time. The next run tries again."
      : "Written from the YouTube description: this video has no subtitles.";
  }
  if (!video.summary) {
    return failed
      ? "No summary yet: the subtitles couldn't be read this time. The next run tries again."
      : "No summary: this video has no subtitles and no description.";
  }
  return null;
}

// One saved YouTube video or Short: thumbnail, title, type, channel, date, summary and its link.
export function VideoCard({ video }: { video: VideoItem }) {
  const titleId = `video-${video.id}-title`;
  const note = summaryNote(video);
  return (
    <article className="ui-video-card" aria-labelledby={titleId}>
      {/* The title link below is the one in the tab order; the thumbnail is the same link for the mouse. */}
      <a className="ui-video-thumb" href={video.url} target="_blank" rel="noreferrer" tabIndex={-1} aria-hidden="true">
        {video.thumbnail_url ? (
          <img src={video.thumbnail_url} alt="" loading="lazy" />
        ) : (
          <IconBrandYoutube size={22} stroke={1.75} />
        )}
      </a>
      <div className="ui-video-body">
        <div className="ui-video-meta">
          <Chip>{video.is_short ? "Short" : "Video"}</Chip>
          <span className="ui-video-channel" title={video.channel}>
            {video.channel}
          </span>
          <span className="ui-summary-dot" aria-hidden="true" />
          <span className="ui-video-date">{formatDate(video.published_at)}</span>
        </div>
        <h3 className="ui-video-title" id={titleId}>
          <a href={video.url} target="_blank" rel="noreferrer" title={video.title}>
            {video.title}
            <span className="sr-only"> (opens YouTube in a new tab)</span>
          </a>
        </h3>
        {video.summary && <p className="ui-video-summary">{video.summary}</p>}
        {note && <p className="ui-video-note">{note}</p>}
        <div className="ui-video-foot">
          <ExternalLink href={video.url} size="sm">
            {displayLink(video.url)}
          </ExternalLink>
        </div>
      </div>
    </article>
  );
}

// Same footprint as a VideoCard while the list loads.
export function VideoCardSkeleton() {
  return (
    <article className="ui-video-card" aria-hidden="true">
      <div className="ui-video-thumb ui-sk" />
      <div className="ui-video-body">
        <div className="ui-video-meta">
          <span className="ui-sk ui-sk-text">Video</span>
          <span className="ui-sk ui-sk-text">Microsoft Azure, 7 Dec 2026</span>
        </div>
        <span className="ui-sk ui-sk-text ui-video-title">Fabric capacity billing explained in ten minutes</span>
        <span className="ui-sk ui-sk-text">The video walks through how capacity is billed and</span>
        <span className="ui-sk ui-sk-text">which settings change the monthly cost for a team.</span>
        <span className="ui-sk ui-sk-text">youtube.com/watch?v=AAAAAAAAAAA</span>
      </div>
    </article>
  );
}
