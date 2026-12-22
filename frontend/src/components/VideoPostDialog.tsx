import { useEffect, useRef, useState } from "react";
import { Button, Loader, Modal, TextInput } from "@mantine/core";
import { IconArrowLeft, IconBrandLinkedin, IconCircleCheck, IconRefresh, IconSend } from "@tabler/icons-react";
import * as api from "../api";
import { ApiError } from "../api";
import { formatDateTime } from "../lib/format";
import { notify } from "../lib/notify";
import { isPostableStage } from "../lib/savedVideos";
import { DownloadButton } from "./DownloadVideoButton";
import { VideoPoster } from "./VideoPoster";
import { ConfirmDialog } from "./ui/ConfirmDialog";
import { CopyCaptionButton } from "./ui/CopyCaptionButton";
import { ExternalLink } from "./ui/ExternalLink";
import { Notice } from "./ui/Notice";

const CHECK_EVERY_MS = 3000; // while LinkedIn takes the video, the dialog asks how it's going this often

const STEP_TEXT: Record<string, string> = {
  upload: "Uploading the video to LinkedIn",
  processing: "LinkedIn is processing the video",
  post: "Creating the post",
};

type Props = {
  /** The saved video (with `saved`), as the page last read it. */
  video: api.VideoItem;
  token: string | null;
  /** null while it loads. */
  linkedin: api.LinkedInStatus | null;
  /** The video's review (its approved caption); null while it loads. */
  review: api.VideoReview | null;
  reviewError: string | null;
  onRetryReview: () => void;
  /** The links that download the MP4 (for posting by hand). */
  links: api.SavedVideoLinks | null;
  linksError: string | null;
  onRetryLinks: () => void;
  onClose: () => void;
  /** The video changed on the server (posting started or ended, marked as posted): show it in place. */
  onChanged: (fresh: api.VideoItem) => void;
};

// Post on LinkedIn for a saved video: "Publish on LinkedIn" (anyone, while LinkedIn is ready), after a "Post on
// LinkedIn now?" question. The upload runs on the server in the background (minutes); the dialog checks back every few
// seconds and can be closed meanwhile: the app sends a notification when it's done. Otherwise (or by choice) the
// manual steps: download, copy, post on LinkedIn, confirm here. Mount it with key={saved id} so each video starts
// fresh.
export function VideoPostDialog({
  video,
  token,
  linkedin,
  review,
  reviewError,
  onRetryReview,
  links,
  linksError,
  onRetryLinks,
  onClose,
  onChanged,
}: Props) {
  const saved = video.saved!;
  const publishable = linkedin?.can_post === true;
  const [manual, setManual] = useState(false);
  const [postUrl, setPostUrl] = useState("");
  const [busy, setBusy] = useState<"publish" | "mark" | null>(null);
  const [attempt, setAttempt] = useState<api.VideoPublishAttempt | null>(saved.publish_attempt);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<"publish" | "retry" | null>(null);

  const posted = saved.review_stage === "posted";
  const state = posted ? null : (attempt?.state ?? null);
  const sending = state === "Sending";
  const unknown = state === "Unknown";
  const postable = isPostableStage(review?.stage);
  const caption = postable ? (review?.caption?.text ?? "") : "";
  const savedId = saved.id;

  // The latest callbacks, so the check below keeps its rhythm however often the page re-renders.
  const onChangedRef = useRef(onChanged);
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onChangedRef.current = onChanged;
    onCloseRef.current = onClose;
  });

  // While the upload runs: ask every few seconds; once it ends, say so (and close when it's posted).
  useEffect(() => {
    if (!sending || !token) return;
    let stopped = false;
    const timer = window.setInterval(async () => {
      try {
        const fresh = await api.getVideoPublishState(token, savedId);
        if (stopped) return;
        setAttempt(fresh.attempt);
        onChangedRef.current(fresh.video);
        if (fresh.attempt?.state === "Posted") {
          notify.success({ title: "Posted on LinkedIn", message: `“${video.title}” is on LinkedIn now.` });
          onCloseRef.current();
        }
      } catch {
        // A missed check is tried again on the next tick.
      }
    }, CHECK_EVERY_MS);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [sending, token, savedId, video.title]);

  function close() {
    if (busy === null) onClose();
  }

  function confirmed() {
    const retry = confirming === "retry";
    setConfirming(null);
    void handlePublish(retry);
  }

  async function handlePublish(confirmNotPosted: boolean) {
    if (!token) return;
    setBusy("publish");
    setRefusal(null);
    try {
      const result = await api.publishVideo(token, savedId, confirmNotPosted);
      setAttempt(result.attempt);
      onChanged(result.video);
      if (result.attempt?.state === "Posted") {
        notify.success({ title: "Posted on LinkedIn", message: `“${video.title}” is on LinkedIn now.` });
        onClose();
      }
    } catch (err) {
      setRefusal(err instanceof ApiError ? err.message : "Couldn't reach the app. Please try again.");
      // It may have started from elsewhere meanwhile (another person, or its schedule).
      api
        .getVideoPublishState(token, savedId)
        .then((fresh) => {
          setAttempt(fresh.attempt);
          onChanged(fresh.video);
        })
        .catch(() => undefined);
    } finally {
      setBusy(null);
    }
  }

  async function handleMarkPosted() {
    if (!token) return;
    setBusy("mark");
    try {
      const updated = await api.markVideoPosted(token, savedId, postUrl.trim() || undefined);
      onChanged(updated);
      notify.success({ title: "Marked as posted", message: `“${video.title}” is recorded as posted on LinkedIn.` });
      onClose();
    } catch (err) {
      notify.error({
        title: "Could not mark this as posted",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setBusy(null);
    }
  }

  const who =
    linkedin?.target === "page" ? "the company page" : (linkedin?.author_name ?? "the profile in backend/.env");
  const where = linkedin?.target === "page" ? "company page" : "personal profile";
  const place =
    linkedin?.target === "page"
      ? "the company page"
      : linkedin?.author_name
        ? `${linkedin.author_name}'s LinkedIn profile`
        : "the LinkedIn profile in backend/.env";

  const linkField = (
    <TextInput
      label="Link to the post"
      description="Optional. Paste it from LinkedIn so others can open it."
      placeholder="https://www.linkedin.com/feed/update/…"
      value={postUrl}
      onChange={(e) => setPostUrl(e.currentTarget.value)}
    />
  );

  // The approved caption: loading, couldn't load, not approved, or the caption.
  let captionState = null;
  if (reviewError && !review) {
    captionState = (
      <Notice
        tone="error"
        action={
          <Button variant="default" onClick={onRetryReview}>
            Retry
          </Button>
        }
      >
        Couldn't load the approved caption. {reviewError}
      </Notice>
    );
  } else if (!review) {
    captionState = <div className="ui-sk ui-video-review-sk" aria-hidden="true" />;
  } else if (!postable && !posted) {
    captionState = (
      <Notice tone="warning">
        This video can be posted once the Director approves its caption. Send it for approval from its Preview.
      </Notice>
    );
  }

  let body;
  if (posted) {
    body = (
      <>
        <Notice tone="success" title="It's posted">
          “{video.title}” is on LinkedIn.{" "}
          {saved.post_url && (
            <ExternalLink href={saved.post_url} size="sm">
              View post
            </ExternalLink>
          )}
        </Notice>
        <div className="ui-dialog-footer">
          <Button variant="default" onClick={onClose}>
            Close
          </Button>
        </div>
      </>
    );
  } else if (sending) {
    body = (
      <>
        <div className="ui-video-sending" role="status">
          <Loader size="sm" aria-hidden="true" />
          <div>
            <p className="ui-video-sending-step">{STEP_TEXT[attempt?.step ?? "upload"] ?? STEP_TEXT.upload}…</p>
            <p className="ui-video-sending-note">
              This can take a few minutes. You can close this: the app sends you a notification when it's posted.
            </p>
          </div>
        </div>
        <div className="ui-dialog-footer">
          <Button variant="default" onClick={onClose}>
            Close
          </Button>
        </div>
      </>
    );
  } else if (unknown) {
    body = (
      <>
        <div className="ui-dialog-fields">
          <Notice tone="warning" title="LinkedIn didn't confirm this post">
            It may or may not be on{" "}
            {linkedin?.profile_url ? (
              <ExternalLink href={linkedin.profile_url} size="sm">
                {who}'s profile
              </ExternalLink>
            ) : linkedin?.page_url ? (
              <ExternalLink href={linkedin.page_url} size="sm">
                the company page
              </ExternalLink>
            ) : (
              "LinkedIn"
            )}
            . Look there first. If the video is there, paste its link and press Mark as posted. If it isn't,
            {publishable ? " press Try again." : " post it by hand, then mark it as posted."}
          </Notice>
          {refusal && <Notice tone="error">{refusal}</Notice>}
          {linkField}
        </div>
        <div className="ui-dialog-footer">
          <Button variant="default" onClick={close} disabled={busy !== null}>
            Cancel
          </Button>
          {publishable && (
            <Button
              variant="default"
              leftSection={<IconRefresh size={18} stroke={1.75} aria-hidden="true" />}
              loading={busy === "publish"}
              disabled={busy === "mark"}
              onClick={() => setConfirming("retry")}
            >
              Try again
            </Button>
          )}
          <Button
            leftSection={<IconCircleCheck size={18} stroke={1.75} aria-hidden="true" />}
            loading={busy === "mark"}
            disabled={busy === "publish"}
            onClick={handleMarkPosted}
          >
            Mark as posted
          </Button>
        </div>
      </>
    );
  } else if (!manual && publishable) {
    body = (
      <>
        <p className="ui-source-dialog-note">
          This posts the video on LinkedIn now, visible to everyone, as <strong>{who}</strong> ({where}), with its
          approved caption.
          {saved.review_stage === "scheduled" && saved.scheduled_for
            ? ` It is scheduled for ${formatDateTime(saved.scheduled_for)}; posting now replaces that.`
            : ""}
        </p>
        {captionState ?? (
          <div className="ui-postnow-preview" data-media="video">
            <span className="ui-postnow-preview-video">
              <VideoPoster url={saved.poster_url} />
            </span>
            <div className="ui-postnow-preview-text" tabIndex={0} aria-label="Approved caption">
              {caption}
            </div>
          </div>
        )}
        {state === "Rejected" && (
          <Notice tone="error" title="LinkedIn didn't post it">
            {attempt?.message ?? "LinkedIn refused it."} Nothing was posted, so you can try again.
          </Notice>
        )}
        {refusal && <Notice tone="error">{refusal}</Notice>}
        <div className="ui-dialog-footer">
          {busy === "publish" ? (
            <p className="ui-dialog-footer-note" role="status">
              Starting the upload…
            </p>
          ) : (
            <span className="ui-dialog-footer-start">
              <Button variant="subtle" onClick={() => setManual(true)}>
                Post it myself instead
              </Button>
            </span>
          )}
          <Button variant="default" onClick={close} disabled={busy !== null}>
            Cancel
          </Button>
          <Button
            leftSection={<IconSend size={18} stroke={1.75} aria-hidden="true" />}
            loading={busy === "publish"}
            disabled={!postable}
            onClick={() => setConfirming("publish")}
          >
            {state === "Rejected" ? "Try again" : "Publish on LinkedIn"}
          </Button>
        </div>
      </>
    );
  } else {
    const why =
      !publishable && linkedin && !linkedin.can_post
        ? `The app can't post to LinkedIn right now. ${linkedin.message ?? ""} Until then, post it by hand and confirm here.`.replace(
            "  ",
            " ",
          )
        : null;
    body = (
      <>
        <p className="ui-source-dialog-note">
          {why ?? `Post “${video.title}” on LinkedIn with its approved caption, then confirm here so everyone knows it's done.`}
        </p>
        {captionState ??
          (caption && (
            <div className="ui-video-caption">
              <div className="ui-video-caption-text">
                <p>{caption}</p>
              </div>
            </div>
          ))}
        <ol className="ui-postnow-steps">
          <li>
            <span>Download the video.</span>
            <DownloadButton links={links} error={linksError} onRetry={onRetryLinks} />
          </li>
          <li>
            <span>Copy the approved caption.</span>
            {caption ? (
              <CopyCaptionButton value={caption} label="Copy the approved caption" />
            ) : (
              <span className="ui-cell-muted">Not approved yet</span>
            )}
          </li>
          <li>
            <span>Publish it on LinkedIn.</span>
            <Button
              component="a"
              href="https://www.linkedin.com/feed/"
              target="_blank"
              rel="noreferrer"
              variant="default"
              leftSection={<IconBrandLinkedin size={18} stroke={1.75} aria-hidden="true" />}
            >
              Open LinkedIn
            </Button>
          </li>
        </ol>
        {linkField}
        <div className="ui-dialog-footer">
          {publishable && (
            <span className="ui-dialog-footer-start">
              <Button
                variant="subtle"
                leftSection={<IconArrowLeft size={18} stroke={1.75} aria-hidden="true" />}
                onClick={() => setManual(false)}
                disabled={busy !== null}
              >
                Publish from the app
              </Button>
            </span>
          )}
          <Button variant="default" onClick={close} disabled={busy !== null}>
            Cancel
          </Button>
          <Button
            loading={busy === "mark"}
            disabled={!postable}
            leftSection={<IconCircleCheck size={18} stroke={1.75} aria-hidden="true" />}
            onClick={handleMarkPosted}
          >
            I posted it
          </Button>
        </div>
      </>
    );
  }

  return (
    <>
      <Modal
        opened
        onClose={close}
        closeOnClickOutside={busy === null && confirming === null}
        closeOnEscape={busy === null && confirming === null}
        withCloseButton={busy === null}
        title="Post on LinkedIn"
        size={600}
        centered
      >
        {body}
      </Modal>
      <ConfirmDialog
        opened={confirming !== null}
        title="Post on LinkedIn now?"
        confirmLabel="Yes, post it"
        onClose={() => setConfirming(null)}
        onConfirm={confirmed}
      >
        The video “{video.title}” goes public on {place}, with its approved caption, where everyone can see it. The
        upload can take a few minutes.
        {confirming === "retry" && " Only do this if you checked LinkedIn and it isn't there."}
      </ConfirmDialog>
    </>
  );
}
