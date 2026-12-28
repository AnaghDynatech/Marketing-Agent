import { useState } from "react";
import { Button } from "@mantine/core";
import {
  IconAlertTriangle,
  IconBrandLinkedin,
  IconCalendarEvent,
  IconCircleCheck,
  IconCircleX,
  IconFilePlus,
  IconLinkOff,
  IconPhoto,
  IconPlayerPlay,
  IconSend,
  type Icon,
} from "@tabler/icons-react";
import type { AssistantConfirm } from "../../api";

const ACTION_ICON: Record<string, Icon> = {
  generate_post: IconFilePlus,
  generate_image: IconPhoto,
  submit_for_review: IconSend,
  publish_post: IconBrandLinkedin,
  schedule_post: IconCalendarEvent,
  remove_post_from_linkedin: IconLinkOff,
  submit_video_for_review: IconSend,
  post_video: IconBrandLinkedin,
  schedule_video: IconCalendarEvent,
  remove_video_from_linkedin: IconLinkOff,
};

// An action the Assistant wants to take that makes something new or tells other people (making a post, sending it
// for review, posting on LinkedIn): what it will do, anything to know first, and Go ahead / Not now. Nothing happens until the person
// presses Go ahead; typing in the composer instead means "not that". Afterwards the card says what they chose.
export function ConfirmCard({
  confirm,
  interactive,
  busy,
  onDecide,
}: {
  confirm: AssistantConfirm;
  /** The card waiting at the end of the chat (buttons work). */
  interactive: boolean;
  busy?: boolean;
  onDecide?: (approved: boolean) => void;
}) {
  const [pressed, setPressed] = useState<boolean | null>(null);
  const ActionIcon = ACTION_ICON[confirm.name] ?? IconPlayerPlay;
  const decided = confirm.decision !== null;

  if (decided) {
    const yes = confirm.decision === "approved";
    let outcome = yes ? "You said go ahead" : "You said not now";
    if (yes && confirm.interrupted) outcome = "You said go ahead, but it didn't run";
    return (
      <section className="ui-goahead-card" data-decided={yes ? "yes" : "no"} aria-label="The Assistant's request">
        <header className="ui-goahead-outcome">
          {yes && !confirm.interrupted ? (
            <IconCircleCheck size={16} stroke={1.75} aria-hidden="true" />
          ) : (
            <IconCircleX size={16} stroke={1.75} aria-hidden="true" />
          )}
          <span>{outcome}</span>
        </header>
        <p className="ui-goahead-title">{confirm.title}</p>
        {confirm.lines[0] && <p className="ui-goahead-detail">{confirm.lines[0]}</p>}
        {yes && confirm.interrupted && (
          <p className="ui-goahead-detail">The reply stopped before it could run. Ask again if you still want it.</p>
        )}
        {confirm.note && (
          <p className="ui-goahead-detail">
            <span className="ui-goahead-note-label">You wrote: </span>
            {confirm.note}
          </p>
        )}
      </section>
    );
  }

  const decide = (approved: boolean) => {
    setPressed(approved);
    onDecide?.(approved);
  };
  const working = Boolean(busy);
  return (
    <section className="ui-goahead-card" aria-label="The Assistant asks before it goes ahead">
      <header className="ui-goahead-head">
        <span className="ui-tile" data-size="sm" aria-hidden="true">
          <ActionIcon size={16} stroke={1.75} />
        </span>
        <div className="ui-goahead-head-text">
          <span className="ui-goahead-eyebrow">Asks before it goes ahead</span>
          <p className="ui-goahead-title">{confirm.title}</p>
        </div>
      </header>
      {confirm.lines.length > 0 && (
        <ul className="ui-goahead-lines">
          {confirm.lines.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      {confirm.warnings.length > 0 && (
        <ul className="ui-goahead-warnings" aria-label="Good to know first">
          {confirm.warnings.map((w) => (
            <li key={w}>
              <IconAlertTriangle size={16} stroke={1.75} aria-hidden="true" />
              <span>{w}</span>
            </li>
          ))}
        </ul>
      )}
      <footer className="ui-goahead-footer">
        <span className="ui-goahead-hint">
          {interactive ? "Or type what to change below." : "Waiting for the reply to finish…"}
        </span>
        <div className="ui-goahead-actions">
          <Button
            variant="default"
            onClick={() => decide(false)}
            disabled={!interactive || working}
            loading={working && pressed === false}
          >
            Not now
          </Button>
          <Button onClick={() => decide(true)} disabled={!interactive || working} loading={working && pressed === true}>
            Go ahead
          </Button>
        </div>
      </footer>
    </section>
  );
}
