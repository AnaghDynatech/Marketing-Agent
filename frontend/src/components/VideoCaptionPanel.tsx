import { Button, Input, Textarea, TextInput } from "@mantine/core";
import { IconArrowBackUp, IconRefresh, IconSparkles } from "@tabler/icons-react";
import type * as api from "../api";
import { formatDate, formatDateTime } from "../lib/format";
import { isDueVideo, isPostableStage } from "../lib/savedVideos";
import { stageLabel, videoStatusValue } from "../lib/status";
import { MarkedCaption, NotInVideoNotice } from "./NotInVideo";
import { CopyCaptionButton } from "./ui/CopyCaptionButton";
import { Notice } from "./ui/Notice";
import { StatusChip } from "./ui/StatusChip";

export const LINKEDIN_MAX_CHARS = 3000; // LinkedIn's limit for a post's text
const ASK_MAX_CHARS = 1000; // of what the person asks AI for

// The saved video's LinkedIn caption in its Preview, by where its review is:
// - Draft without a caption: Generate caption (AI writes it from the video's transcript, read when it was saved), with
//   what it should focus on, if the person says so.
// - Draft with a caption, or sent back with the reviewer's comment: the caption to edit, "Tell AI what to change", Undo
//   and Write again.
// - In Marketing or Director review: the caption as sent, read-only (it can't change while it is reviewed).
// - Ready to post or scheduled: the approved caption, read-only, with Copy (and when it is scheduled). Posted: the
//   caption it was posted with.
// Presentational: the caller (useSavedVideoDialogs) owns the review, the box's text and the AI calls.
export function VideoCaptionPanel({
  review,
  loadError,
  onRetryLoad,
  caption,
  onCaptionChange,
  writing,
  typing,
  writeError,
  ask,
  onAskChange,
  couldNot,
  onGenerate,
  onChangeWithAi,
  onUndo,
  onRewrite,
  postedAt,
  postedBy,
}: {
  /** Null while it loads. */
  review: api.VideoReview | null;
  loadError: string | null;
  onRetryLoad: () => void;
  /** The box's text (a draft's caption as the person edits it). */
  caption: string;
  onCaptionChange: (text: string) => void;
  /** AI is writing the caption. */
  writing: boolean;
  /** A new caption is typing itself into the box. */
  typing: boolean;
  /** Why AI couldn't write the caption. */
  writeError: string | null;
  /** What the person wants AI to write or change, in their words. */
  ask: string;
  onAskChange: (text: string) => void;
  /** The part of their last request AI left out, and why. */
  couldNot: string | null;
  onGenerate: () => void;
  /** Changes the caption in the box as asked. */
  onChangeWithAi: () => void;
  /** Puts back the text before AI's last change. */
  onUndo: () => void;
  onRewrite: () => void;
  postedAt: string | null;
  postedBy: string | null;
}) {
  let body;
  if (loadError && !review) {
    body = (
      <Notice
        tone="error"
        action={
          <Button variant="default" leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />} onClick={onRetryLoad}>
            Retry
          </Button>
        }
      >
        Couldn't load the caption. {loadError}
      </Notice>
    );
  } else if (!review) {
    body = <div className="ui-sk ui-video-review-sk" aria-hidden="true" />;
  } else if (review.stage === "draft") {
    body = (
      <>
        {review.comment && (
          <Notice tone="warning" title="Changes requested">
            {review.comment.by ?? "A reviewer"} ({stageLabel(review.comment.stage)}) sent it back
            {review.comment.at ? ` on ${formatDate(review.comment.at)}` : ""}: “{review.comment.note}” Edit the caption or
            have AI write it again, then send it again.
          </Notice>
        )}
        {writeError && (
          <Notice
            tone="error"
            action={
              review.caption && (
                <Button variant="default" onClick={ask.trim() ? onChangeWithAi : onRewrite}>
                  Try again
                </Button>
              )
            }
          >
            {writeError}
          </Notice>
        )}
        {!writing && !typing && <NotInVideoNotice text={caption} marks={review.caption?.not_in_video} />}
        {couldNot && !writing && (
          <Notice tone="info" title="Not everything you asked for">
            {couldNot}
          </Notice>
        )}
        {writing ? (
          <AiWriting />
        ) : review.caption || typing ? (
          <DraftCaption
            review={review}
            caption={caption}
            onCaptionChange={onCaptionChange}
            typing={typing}
            ask={ask}
            onAskChange={onAskChange}
            onChangeWithAi={onChangeWithAi}
            onUndo={onUndo}
            onRewrite={onRewrite}
          />
        ) : (
          <div className="ui-video-generate">
            <p>
              AI writes the caption from what is said in the video (its transcript, read when the video was saved). You can
              edit it, then send it for approval: Marketing reviews it first, then the Director.
            </p>
            <AskAi
              label="What should the caption focus on? (optional)"
              placeholder="For example: time saved for warehouse teams, friendly tone, short"
              value={ask}
              onChange={onAskChange}
              onSubmit={onGenerate}
              button="Generate caption"
              primary
            />
          </div>
        )}
      </>
    );
  } else {
    body = <ReadOnlyCaption review={review} postedAt={postedAt} postedBy={postedBy} />;
  }

  const chip = review && (review.stage !== "draft" || review.changes_requested) && (
    <>
      <StatusChip
        kind="video"
        value={videoStatusValue({ status: "ready", review_stage: review.stage, changes_requested: review.changes_requested })}
      />
      {isDueVideo({ review_stage: review.stage, scheduled_for: review.scheduled_for }) && (
        <StatusChip tone="danger" label="Due now" withIcon={false} />
      )}
    </>
  );

  return (
    <section className="ui-video-review" aria-label="LinkedIn caption" aria-busy={(!review && !loadError) || undefined}>
      <div className="ui-video-review-head">
        <h3 className="ui-video-review-title">LinkedIn caption</h3>
        {chip}
      </div>
      {body}
    </section>
  );
}

// While AI writes the caption: what it is doing, in the box's place and size (no spinner).
function AiWriting() {
  return (
    <div className="ui-ai-writing" role="status" aria-live="polite">
      <div className="ui-ai-writing-head">
        <IconSparkles size={18} stroke={1.75} aria-hidden="true" />
        <span>AI is writing the caption</span>
        <span className="ui-ai-writing-dots" aria-hidden="true">
          <i />
          <i />
          <i />
        </span>
      </div>
      <div className="ui-ai-writing-lines" aria-hidden="true">
        <span />
        <span />
        <span />
        <span />
        <span />
        <span />
      </div>
    </div>
  );
}

// What the person wants, in their own words, and the button that has AI do it. Enter does it too.
function AskAi({
  label,
  placeholder,
  value,
  onChange,
  onSubmit,
  button,
  disabled = false,
  primary = false,
}: {
  label: string;
  placeholder: string;
  value: string;
  onChange: (text: string) => void;
  onSubmit: () => void;
  button: string;
  disabled?: boolean;
  primary?: boolean;
}) {
  return (
    <form
      className="ui-video-ask"
      onSubmit={(e) => {
        e.preventDefault();
        if (!disabled) onSubmit();
      }}
    >
      <TextInput
        label={label}
        placeholder={placeholder}
        value={value}
        maxLength={ASK_MAX_CHARS}
        onChange={(e) => onChange(e.currentTarget.value)}
      />
      <Button
        type="submit"
        variant={primary ? "filled" : "default"}
        disabled={disabled}
        leftSection={<IconSparkles size={18} stroke={1.75} aria-hidden="true" />}
      >
        {button}
      </Button>
    </form>
  );
}

function DraftCaption({
  review,
  caption,
  onCaptionChange,
  typing,
  ask,
  onAskChange,
  onChangeWithAi,
  onUndo,
  onRewrite,
}: {
  review: api.VideoReview;
  caption: string;
  onCaptionChange: (text: string) => void;
  typing: boolean;
  ask: string;
  onAskChange: (text: string) => void;
  onChangeWithAi: () => void;
  onUndo: () => void;
  onRewrite: () => void;
}) {
  const written = review.caption;
  const canUndo = Boolean(written?.previous) && written?.previous !== caption;
  let description = "Edit it before you send it for approval.";
  if (written?.source === "ai" && written.note) description = written.note;
  else if (written?.source === "sent")
    description = `As it was sent for approval${written.written_at ? ` on ${formatDate(written.written_at)}` : ""}. Edit it before you send it again.`;
  return (
    <div className="ui-video-caption">
      <Input.Wrapper id="video-caption" label="Caption and hashtags" description={description}>
        <Textarea
          id="video-caption"
          placeholder="Write the caption for the post."
          autosize
          minRows={7}
          maxRows={14}
          value={caption}
          readOnly={typing}
          aria-busy={typing || undefined}
          onChange={(e) => onCaptionChange(e.currentTarget.value)}
        />
      </Input.Wrapper>
      <div className="ui-video-caption-meta">
        <span data-over={caption.length > LINKEDIN_MAX_CHARS || undefined}>
          {caption.length.toLocaleString("en-IN")} of {LINKEDIN_MAX_CHARS.toLocaleString("en-IN")} characters
        </span>
        {canUndo && (
          <Button
            variant="subtle"
            size="sm"
            className="ui-video-caption-undo"
            disabled={typing}
            onClick={onUndo}
            leftSection={<IconArrowBackUp size={16} stroke={1.75} aria-hidden="true" />}
          >
            Undo the last change
          </Button>
        )}
        <Button
          variant="default"
          size="sm"
          disabled={typing}
          onClick={onRewrite}
          leftSection={
            typing ? (
              <IconSparkles size={16} stroke={1.75} aria-hidden="true" />
            ) : (
              <IconRefresh size={16} stroke={1.75} aria-hidden="true" />
            )
          }
        >
          {typing ? "Writing…" : "Write again"}
        </Button>
      </div>
      <AskAi
        label="Tell AI what to change"
        placeholder="For example: make the first line stronger, or focus on cost"
        value={ask}
        onChange={onAskChange}
        onSubmit={onChangeWithAi}
        button="Change it"
        disabled={typing || !ask.trim() || !caption.trim()}
      />
    </div>
  );
}

// Who did what, from the history (newest first): "Sent by Joydeep · 18 Dec 2026, 16:02 IST", "Approved by Mira
// (Marketing) and Dev (Director)".
function reviewLine(review: api.VideoReview): string {
  const [latest] = review.history;
  if (!latest) return "";
  const sent = `Sent by ${latest.requested_by ?? "someone"}${latest.requested_at ? ` · ${formatDateTime(latest.requested_at)}` : ""}`;
  if (review.stage === "marketing_review") return `${sent}. Waiting for Marketing.`;
  const marketing = review.history.find((h) => h.stage === "marketing" && h.status === "approved");
  const byMarketing = marketing?.reviewed_by ? `${marketing.reviewed_by} (Marketing)` : "Marketing";
  if (review.stage === "director_review") return `${sent}. Approved by ${byMarketing}; waiting for the Director.`;
  const director = review.history.find((h) => h.stage === "director" && h.status === "approved");
  if (!director) return sent;
  return `Approved by ${byMarketing} and ${director.reviewed_by ?? "the Director"} (Director)${
    director.reviewed_at ? ` · ${formatDateTime(director.reviewed_at)}` : ""
  }`;
}

function ReadOnlyCaption({
  review,
  postedAt,
  postedBy,
}: {
  review: api.VideoReview;
  postedAt: string | null;
  postedBy: string | null;
}) {
  const text = review.caption?.text ?? "";
  const marks = review.stage === "posted" ? undefined : review.caption?.not_in_video; // posted: nothing left to check
  const ready = isPostableStage(review.stage);
  let note: string;
  if (review.stage === "posted") {
    note = `Posted on LinkedIn${postedAt ? ` on ${formatDate(postedAt)}` : ""}${postedBy ? ` by ${postedBy}` : ""}.`;
  } else {
    note = reviewLine(review);
  }
  const scheduled =
    review.stage === "scheduled" && review.scheduled_for
      ? `Scheduled for ${formatDateTime(review.scheduled_for)}${review.scheduled_by ? ` by ${review.scheduled_by}` : ""}. ` +
        "A reminder comes then; someone posts it on LinkedIn and confirms it here."
      : null;
  return (
    <div className="ui-video-caption">
      {text ? (
        <div className="ui-video-caption-text" data-copyable={ready || undefined}>
          <MarkedCaption text={text} marks={marks} />
          {ready && <CopyCaptionButton value={text} label="Copy the approved caption" />}
        </div>
      ) : (
        <p className="ui-video-caption-none">No caption was recorded for this video.</p>
      )}
      <NotInVideoNotice text={text} marks={marks} />
      {scheduled && <p className="ui-video-caption-note">{scheduled}</p>}
      {note && <p className="ui-video-caption-note">{note}</p>}
      {(review.stage === "marketing_review" || review.stage === "director_review") && (
        <p className="ui-video-caption-note">
          The caption can't change while it is reviewed. A reviewer can send it back to you with changes.
        </p>
      )}
    </div>
  );
}
