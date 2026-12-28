import { Button } from "@mantine/core";
import { IconSend } from "@tabler/icons-react";
import type * as api from "../../api";
import { canSendForApproval } from "../../lib/savedVideos";
import type { ChatVideos } from "../../lib/useChatVideos";

// Under a video's caption in the chat: sends the video for approval, after it shows the caption and asks. Only while the
// video is a saved draft; once it is sent, its status next to Preview says where it is.
export function SendVideoButton({ video, videos }: { video: api.VideoItem | undefined; videos: ChatVideos }) {
  if (!video || !canSendForApproval(video.saved)) return null;
  return (
    <div className="ui-found-send">
      <Button
        size="sm"
        leftSection={<IconSend size={16} stroke={1.75} aria-hidden="true" />}
        onClick={() => videos.onSend(video)}
        aria-label={`Send “${video.title}” for approval`}
      >
        {video.saved?.changes_requested ? "Send again" : "Send for approval"}
      </Button>
    </div>
  );
}
