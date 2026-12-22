import { useState } from "react";
import { Button, Modal, TextInput } from "@mantine/core";
import {
  IconArrowLeft,
  IconBrandLinkedin,
  IconCircleCheck,
  IconDownload,
  IconRefresh,
  IconSend,
} from "@tabler/icons-react";
import * as api from "../api";
import { ApiError } from "../api";
import { notify } from "../lib/notify";
import { ConfirmDialog } from "./ui/ConfirmDialog";
import { CopyCaptionButton } from "./ui/CopyCaptionButton";
import { ExternalLink } from "./ui/ExternalLink";
import { Notice } from "./ui/Notice";

const fullText = (item: api.SelectedContentItem) =>
  [item.caption, item.hashtags.join(" ")].filter(Boolean).join("\n\n");

// The approved post as it will go out: the image (whole) beside the caption and hashtags.
function PostPreview({ item }: { item: api.SelectedContentItem }) {
  return (
    <div className="ui-postnow-preview">
      {item.image_url ? (
        <img src={api.imageUrl(item.image_url)} alt={item.image_text || item.topic_name || "The post's image"} />
      ) : (
        <span className="ui-postnow-preview-noimage">No image</span>
      )}
      <div className="ui-postnow-preview-text" tabIndex={0} aria-label="Caption and hashtags">
        {item.caption}
        {item.hashtags.length > 0 && <p className="ui-postnow-preview-tags">{item.hashtags.join(" ")}</p>}
      </div>
    </div>
  );
}

type Props = {
  /** The post, as the page last read it (its status and last publish try stay current while the dialog is open). */
  item: api.SelectedContentItem;
  token: string | null;
  /** null while it loads. */
  linkedin: api.LinkedInStatus | null;
  onClose: () => void;
  /** Something changed on the server: read the list again. */
  onChanged: () => void;
};

// Post now: "Publish on LinkedIn" (anyone, while LinkedIn is ready), after a "Post on LinkedIn now?" question;
// otherwise (or by choice) the manual steps: copy, post on LinkedIn, confirm here. Mount it with key={item.id} so each
// post starts fresh.
export function PostNowDialog({ item, token, linkedin, onClose, onChanged }: Props) {
  const publishable = linkedin?.can_post === true;
  const [manual, setManual] = useState(!publishable);
  const [postUrl, setPostUrl] = useState("");
  const [busy, setBusy] = useState<"publish" | "mark" | null>(null);
  const [outcome, setOutcome] = useState<api.PublishOutcome | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  // The question before anything is posted: "publish" for a first try or after a refusal, "retry" after a try
  // LinkedIn didn't confirm (then the person must have checked LinkedIn first).
  const [confirming, setConfirming] = useState<"publish" | "retry" | null>(null);

  const posted = item.status === "Posted";
  const attempt = item.publish_attempt?.state ?? null;
  const unknown = !posted && (outcome?.state === "unknown" || (attempt === "Unknown" && outcome === null));
  const sending = !posted && attempt === "Sending" && busy === null;
  const topic = item.topic_name ?? "The post";
  const who =
    linkedin?.target === "page" ? "the company page" : (linkedin?.author_name ?? "the profile in backend/.env");
  const where = linkedin?.target === "page" ? "company page" : "personal profile";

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
      const result = await api.publishPost(token, item.post_id, confirmNotPosted);
      setOutcome(result);
      onChanged();
      if (result.state === "posted") {
        notify.success({
          title: "Posted on LinkedIn",
          message: `"${topic}" is on LinkedIn now.`,
        });
        onClose();
      }
    } catch (err) {
      setRefusal(err instanceof ApiError ? err.message : "Couldn't reach the app. Please try again.");
      onChanged();
    } finally {
      setBusy(null);
    }
  }

  async function handleMarkPosted() {
    if (!token) return;
    setBusy("mark");
    try {
      await api.markPosted(token, item.post_id, item.platform ?? "LinkedIn", postUrl.trim() || undefined);
      notify.success({
        title: "Marked as posted",
        message: `"${topic}" is recorded as posted.`,
      });
      onChanged();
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

  const linkField = (
    <TextInput
      label="Link to the post"
      description="Optional. Paste it from LinkedIn so others can open it."
      placeholder="https://www.linkedin.com/feed/update/…"
      value={postUrl}
      onChange={(e) => setPostUrl(e.currentTarget.value)}
    />
  );

  let body;
  if (posted) {
    body = (
      <>
        <Notice tone="success" title="It's posted">
          "{topic}" is already on LinkedIn.{" "}
          {item.post_url && (
            <ExternalLink href={item.post_url} size="sm">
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
            . Look there first. If the post is there, paste its link and press Mark as posted. If it isn't,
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
          This publishes it on LinkedIn now, visible to everyone, as <strong>{who}</strong> ({where}).
        </p>
        <PostPreview item={item} />
        {sending && <Notice tone="info">It's being published right now. This page updates when it's done.</Notice>}
        {outcome?.state === "rejected" && (
          <Notice tone="error" title="LinkedIn didn't post it">
            {outcome.message} Nothing was posted, so you can try again.
          </Notice>
        )}
        {refusal && <Notice tone="error">{refusal}</Notice>}
        <div className="ui-dialog-footer">
          {busy === "publish" ? (
            <p className="ui-dialog-footer-note" role="status">
              Publishing… this can take up to a minute while LinkedIn processes the image.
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
            disabled={sending}
            onClick={() => setConfirming("publish")}
          >
            {outcome?.state === "rejected" ? "Try again" : "Publish on LinkedIn"}
          </Button>
        </div>
      </>
    );
  } else {
    const why =
      !publishable && linkedin && !linkedin.can_post
        ? `The app can't publish right now. ${linkedin.message ?? ""} Until then, post it by hand and confirm here.`.replace(
            "  ",
            " ",
          )
        : null;
    body = (
      <>
        <p className="ui-source-dialog-note">
          {why ?? "Copy the post, publish it on LinkedIn, then confirm here so everyone knows it's done."}
        </p>
        <ol className="ui-postnow-steps">
          <li>
            <span>Copy the caption and hashtags.</span>
            <CopyCaptionButton value={fullText(item)} label="Copy caption and hashtags" />
          </li>
          {item.image_url && (
            <li>
              <span>Download the image.</span>
              <Button
                component="a"
                href={api.imageUrl(item.image_url)}
                target="_blank"
                rel="noreferrer"
                download
                variant="default"
                leftSection={<IconDownload size={18} stroke={1.75} aria-hidden="true" />}
              >
                Open image
              </Button>
            </li>
          )}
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
            leftSection={<IconCircleCheck size={18} stroke={1.75} aria-hidden="true" />}
            onClick={handleMarkPosted}
          >
            I posted it
          </Button>
        </div>
      </>
    );
  }

  const place =
    linkedin?.target === "page"
      ? "the company page"
      : linkedin?.author_name
        ? `${linkedin.author_name}'s LinkedIn profile`
        : "the LinkedIn profile in backend/.env";
  return (
    <>
      <Modal
        opened
        onClose={close}
        closeOnClickOutside={busy === null && confirming === null}
        closeOnEscape={busy === null && confirming === null}
        withCloseButton={busy === null}
        title="Post now"
        size={560}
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
        "{topic}" goes public on {place} right away, where everyone can see it.
        {confirming === "retry" && " Only do this if you checked LinkedIn and it isn't there."}
      </ConfirmDialog>
    </>
  );
}
