import { IconPencil } from "@tabler/icons-react";
import type { AssistantCaptionCard } from "../../api";
import type { ChatVideos } from "../../lib/useChatVideos";
import { MarkedCaption, NotInVideoNotice } from "../NotInVideo";
import { CopyCaptionButton } from "../ui/CopyCaptionButton";
import { Notice } from "../ui/Notice";
import { ChangeView } from "./PostCard";
import { VideoAction } from "./VideosCard";

const HEADINGS: Record<AssistantCaptionCard["made"], string> = {
  written: "LinkedIn caption written",
  changed: "LinkedIn caption changed",
  same: "LinkedIn caption",
};

// A video's LinkedIn caption in the chat: the whole text as it is now with the words that aren't from the video
// highlighted, what AI left out of the request, and what a change took out and put in. Preview opens the video with the same caption, to edit it by hand and send it for approval.
export function VideoCaptionCard({ card, videos }: { card: AssistantCaptionCard; videos: ChatVideos }) {
  const heading = HEADINGS[card.made];
  return (
    <section className="ui-found" aria-label={`${heading}: ${card.video.title}`}>
      <header className="ui-found-head">
        <span className="ui-tile" data-size="sm" aria-hidden="true">
          <IconPencil size={16} stroke={1.75} />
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
      </div>
    </section>
  );
}
