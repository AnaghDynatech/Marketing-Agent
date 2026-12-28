import { IconBrandLinkedin, IconCalendarEvent, IconLinkOff, IconPencil, IconSend, type Icon } from "@tabler/icons-react";
import type { AssistantCaptionCard, VideoItem } from "../../api";
import { couldNotPost } from "../../lib/savedVideos";
import type { ChatVideos } from "../../lib/useChatVideos";
import { MarkedCaption, NotInVideoNotice } from "../NotInVideo";
import { CopyCaptionButton } from "../ui/CopyCaptionButton";
import { Notice } from "../ui/Notice";
import { ChangeView } from "./PostCard";
import { SendVideoButton } from "./SendVideoButton";
import { VideoAction } from "./VideosCard";

const HEADINGS: Record<AssistantCaptionCard["made"], string> = {
  written: "LinkedIn caption written",
  changed: "LinkedIn caption changed",
  same: "LinkedIn caption",
  submitted: "Sent for approval",
  posting: "Posting on LinkedIn",
  scheduled: "Scheduled to post",
  removed: "Removed from LinkedIn",
};

const TILE_ICON: Partial<Record<AssistantCaptionCard["made"], Icon>> = {
  submitted: IconSend,
  posting: IconBrandLinkedin,
  scheduled: IconCalendarEvent,
  removed: IconLinkOff,
};

// Posting takes minutes, so its card follows the video: where it got to, not only that it was started.
function headingOf(card: AssistantCaptionCard, now: VideoItem | undefined): string {
  const saved = now?.saved;
  if ((card.made === "posting" || card.made === "scheduled") && saved) {
    if (saved.review_stage === "posted") return "Posted on LinkedIn";
    if (saved.publish_attempt?.state === "Sending") return HEADINGS.posting;
    if (saved.publish_attempt?.state === "Unknown") return "Check LinkedIn: it may be posted";
    if (couldNotPost(saved)) return "Couldn't post on LinkedIn";
    if (saved.review_stage === "scheduled") return HEADINGS.scheduled;
    if (saved.publish_attempt?.state === "Posted") return HEADINGS.removed; // it was posted, and taken off since
  }
  return HEADINGS[card.made];
}

// A video's LinkedIn caption in the chat: the whole text as it is now with the words that aren't from the video
// highlighted, what AI left out of the request, and what a change took out and put in. Preview opens the
// video with the same caption, to edit it by hand; Send for approval sends it.
export function VideoCaptionCard({ card, videos }: { card: AssistantCaptionCard; videos: ChatVideos }) {
  const heading = headingOf(card, videos.byId.get(card.video.id));
  const TileIcon = TILE_ICON[card.made] ?? IconPencil;
  return (
    <section className="ui-found" aria-label={`${heading}: ${card.video.title}`}>
      <header className="ui-found-head">
        <span className="ui-tile" data-size="sm" aria-hidden="true">
          <TileIcon size={16} stroke={1.75} />
        </span>
        <div className="ui-found-head-text">
          <span className="ui-found-eyebrow">{card.video.title}</span>
          <h3 className="ui-found-title">{heading}</h3>
        </div>
        <VideoAction video={card.video} videos={videos} />
      </header>
      <div className="ui-found-caption">
        <div className="ui-video-caption-text" data-copyable="">
          <MarkedCaption text={card.text} marks={card.not_in_video} />
          <CopyCaptionButton value={card.text} label="Copy the caption" />
        </div>
        <NotInVideoNotice text={card.text} marks={card.not_in_video} />
        {card.could_not && (
          <Notice tone="info" title="Not everything you asked for">
            {card.could_not}
          </Notice>
        )}
        {card.change && <ChangeView change={card.change} />}
        <SendVideoButton video={videos.byId.get(card.video.id)} videos={videos} />
      </div>
    </section>
  );
}
