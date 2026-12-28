import { useState } from "react";
import { ScheduleDialog } from "../ScheduleDialog";
import { publishRequest, removeRequest, scheduleRequest } from "./commands";

/** What the person can ask for an approved or posted post, from the Post tab and the posts card. */
export interface PostRequests {
  /** Nothing can be asked for now: a reply is being written. */
  disabled: boolean;
  onPublish: (postId: number) => void;
  /** Asks for the day and time first. */
  onSchedule: (postId: number, title: string) => void;
  /** Left out for people who may not take a post off LinkedIn. */
  onRemove?: (postId: number) => void;
}

// The buttons that post, schedule or remove a post send the request to the Assistant (`ask`), which always shows its
// "Go ahead?" card before anything happens. Render `dialog` once in the page.
export function usePostRequests(ask: (text: string) => void, { disabled, mayRemove }: { disabled: boolean; mayRemove: boolean }) {
  const [scheduling, setScheduling] = useState<{ postId: number; title: string } | null>(null);
  const requests: PostRequests = {
    disabled,
    onPublish: (postId) => ask(publishRequest(postId)),
    onSchedule: (postId, title) => setScheduling({ postId, title }),
    onRemove: mayRemove ? (postId) => ask(removeRequest(postId)) : undefined,
  };
  const dialog = (
    <ScheduleDialog
      opened={scheduling !== null}
      busy={false}
      onClose={() => setScheduling(null)}
      onSchedule={(whenIst) => {
        if (scheduling) ask(scheduleRequest(scheduling.postId, whenIst));
        setScheduling(null);
      }}
      note={
        <>
          Pick when to post "{scheduling?.title}". Times are in IST. The Assistant then shows you the post and the time in
          the chat, and schedules it only when you press Go ahead.
        </>
      }
    />
  );
  return { requests, dialog };
}
