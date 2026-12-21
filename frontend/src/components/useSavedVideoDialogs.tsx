import { useEffect, useRef, useState } from "react";
import { Button, Modal, TextInput } from "@mantine/core";
import { IconBrandLinkedin, IconCalendarEvent, IconCalendarOff, IconCircleCheck, IconSend } from "@tabler/icons-react";
import * as api from "../api";
import { ApiError } from "../api";
import { formatDateTime, formatDuration } from "../lib/format";
import { notify } from "../lib/notify";
import { isPostableStage, qualityLabel, savedDetails } from "../lib/savedVideos";
import VideoPreviewModal from "./VideoPreviewModal";
import { DownloadButton } from "./DownloadVideoButton";
import { ScheduleDialog } from "./ScheduleDialog";
import { LINKEDIN_MAX_CHARS, VideoCaptionPanel } from "./VideoCaptionPanel";
import { ConfirmDialog } from "./ui/ConfirmDialog";
import { CopyCaptionButton } from "./ui/CopyCaptionButton";
import { IconButton } from "./ui/IconButton";
import { Notice } from "./ui/Notice";

// The links that play and download one saved video, once loaded. They work for an hour; reused for 50 minutes.
type LoadedLinks = { savedId: number; links: api.SavedVideoLinks; loadedAt: number };
const LINKS_REUSE_MS = 50 * 60 * 1000;
const TYPE_TICK_MS = 40; // a new caption types itself into the box over about TYPE_TICKS * TYPE_TICK_MS
const TYPE_TICKS = 45;

// A caption edited in the Preview but not sent yet, kept while the page is open: `base` is the caption it was edited
// from, so an edit is offered again only while that caption is still the one shown.
type Draft = { text: string; base: string };

// What a saved video offers wherever it is listed (the Video Agent's table, the Saved videos page, the Approved page):
// Preview (plays it here, with its LinkedIn caption), Schedule and Post on LinkedIn (once the Director approved the
// caption, as for an approved post) and Download. Render `dialogs` once in the page; `onUpdated` hears of videos that
// changed (sent for approval, scheduled, posted, or a saved file found missing), to show them in place.
//
// In the Preview, AI writes the caption from the video's transcript (Generate caption; Write again writes a new one);
// the person edits it and sends it for approval: Marketing, then the Director. While it is reviewed the caption is
// read-only; a reviewer can send it back with a comment. Once approved, Schedule sets an IST time for a reminder (the
// app doesn't post by itself), and Post on LinkedIn shows the approved caption to copy; "I posted it" records the post.
export function useSavedVideoDialogs(token: string | null, onUpdated: (fresh: api.VideoItem[]) => void) {
  const [previewing, setPreviewing] = useState<api.VideoItem | null>(null); // the video playing in Preview
  const [posting, setPosting] = useState<api.VideoItem | null>(null); // the video in the Post on LinkedIn dialog
  const [postUrl, setPostUrl] = useState("");
  const [postBusy, setPostBusy] = useState(false);
  const [links, setLinks] = useState<LoadedLinks | null>(null);
  const [linksError, setLinksError] = useState<string | null>(null);

  const [review, setReview] = useState<api.VideoReview | null>(null); // of the video open in Preview or Post
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [caption, setCaption] = useState(""); // the caption box of a draft, as the person edits it
  const [writing, setWriting] = useState(false); // AI is writing the caption
  const [writeError, setWriteError] = useState<string | null>(null);
  const [typing, setTyping] = useState(false); // a new caption is typing itself into the box
  const [confirmRewrite, setConfirmRewrite] = useState(false);
  const [sending, setSending] = useState(false);
  const [scheduling, setScheduling] = useState<api.VideoItem | null>(null); // the video in the Schedule dialog
  const [unscheduling, setUnscheduling] = useState<api.VideoItem | null>(null); // asked to cancel its schedule
  const [scheduleBusy, setScheduleBusy] = useState(false);
  const current = useRef<number | null>(null); // the saved video whose review the dialogs show; late answers are dropped
  const typingTimer = useRef<number | null>(null);
  const drafts = useRef(new Map<number, Draft>());

  function stopTyping() {
    if (typingTimer.current !== null) window.clearInterval(typingTimer.current);
    typingTimer.current = null;
    setTyping(false);
  }

  // A new caption appears word by word, as if AI were typing it (at once when the person prefers reduced motion).
  function typeOut(text: string) {
    stopTyping();
    const words = text.match(/\S+\s*/g) ?? [];
    if (words.length === 0 || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setCaption(text);
      return;
    }
    const perTick = Math.max(1, Math.ceil(words.length / TYPE_TICKS));
    let shown = 0;
    setCaption("");
    setTyping(true);
    typingTimer.current = window.setInterval(() => {
      shown = Math.min(words.length, shown + perTick);
      setCaption(shown >= words.length ? text : words.slice(0, shown).join(""));
      if (shown >= words.length) stopTyping();
    }, TYPE_TICK_MS);
  }

  useEffect(() => () => stopTyping(), []);

  // The links that play and download a saved video work for an hour; reused while fresh (Preview -> Post).
  async function loadLinks(video: api.VideoItem): Promise<api.SavedVideoLinks | null> {
    const saved = video.saved;
    if (!token || !saved) return null;
    if (links?.savedId === saved.id && Date.now() - links.loadedAt < LINKS_REUSE_MS) return links.links;
    setLinks(null);
    setLinksError(null);
    try {
      const loaded = await api.getSavedVideoLinks(token, saved.id);
      setLinks({ savedId: saved.id, links: loaded, loadedAt: Date.now() });
      return loaded;
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "Please try again.";
      setLinksError(message);
      if (err instanceof ApiError && err.status === 404) {
        // The file is gone: the video now offers Try again.
        api
          .lookupVideos(token, [video.id])
          .then(({ items: fresh }) => onUpdated(fresh))
          .catch(() => undefined);
      }
      throw new ApiError(err instanceof ApiError ? err.status : 0, message);
    }
  }

  // The list shows the video's new stage (sent for approval) without being read again.
  function refreshListed(video: api.VideoItem) {
    if (!token) return;
    api
      .lookupVideos(token, [video.id])
      .then(({ items: fresh }) => onUpdated(fresh))
      .catch(() => undefined);
  }

  // The box shows the review's caption, or the person's unsent edit of that same caption.
  function showReview(savedId: number, loaded: api.VideoReview) {
    setReview(loaded);
    const base = loaded.caption?.text ?? "";
    const draft = drafts.current.get(savedId);
    if (loaded.stage === "draft" && draft && draft.base === base) {
      setCaption(draft.text);
    } else {
      drafts.current.delete(savedId);
      setCaption(base);
    }
  }

  async function loadReview(savedId: number) {
    if (!token) return;
    setReviewError(null);
    try {
      const loaded = await api.getVideoReview(token, savedId);
      if (current.current === savedId) showReview(savedId, loaded);
    } catch (err) {
      if (current.current === savedId) {
        setReviewError(err instanceof ApiError ? err.message : "Please try again.");
      }
    }
  }

  // The dialogs now show this saved video: its review is read (again).
  function focus(video: api.VideoItem) {
    const saved = video.saved;
    if (!saved) return;
    if (current.current !== saved.id) {
      stopTyping();
      setReview(null);
      setCaption("");
      setWriting(false);
      setWriteError(null);
    }
    current.current = saved.id;
    if (saved.status === "ready") void loadReview(saved.id);
  }

  function openPreview(video: api.VideoItem) {
    setPreviewing(video);
    focus(video);
    loadLinks(video).catch(() => undefined);
  }

  function closePreview() {
    stopTyping();
    setPreviewing(null);
  }

  // Generate caption (none yet) or Write again: AI writes it from the stored transcript (seconds). A late answer for
  // another video is dropped.
  async function writeCaption(rewrite: boolean) {
    const saved = previewing?.saved;
    if (!token || !saved || !review) return;
    const savedId = saved.id;
    stopTyping();
    setWriting(true);
    setWriteError(null);
    try {
      const written = await api.getVideoCaption(token, savedId, rewrite);
      if (current.current !== savedId) return;
      drafts.current.delete(savedId);
      setReview((r) =>
        r && r.saved_video_id === savedId
          ? {
              ...r,
              caption: {
                text: written.text,
                source: "ai",
                from: written.from,
                note: written.note,
                written_at: written.written_at,
                written_by: written.written_by,
              },
            }
          : r,
      );
      if (written.fresh) typeOut(written.text);
      else setCaption(written.text);
    } catch (err) {
      if (current.current !== savedId) return;
      setWriteError(err instanceof ApiError ? err.message : "The caption couldn't be written. Please try again.");
      if (err instanceof ApiError && err.status === 409) void loadReview(savedId); // reviewed meanwhile
    } finally {
      if (current.current === savedId) setWriting(false);
    }
  }

  // Write again replaces the box; when the person has edited it, they confirm first.
  function rewriteCaption() {
    if (review?.caption && caption.trim() && caption !== review.caption.text) {
      setConfirmRewrite(true);
      return;
    }
    void writeCaption(true);
  }

  function editCaption(text: string) {
    setCaption(text);
    const savedId = previewing?.saved?.id;
    if (savedId !== undefined) drafts.current.set(savedId, { text, base: review?.caption?.text ?? "" });
  }

  async function sendForApproval() {
    const video = previewing;
    const saved = video?.saved;
    if (!token || !video || !saved) return;
    const again = review?.changes_requested ?? false;
    setSending(true);
    try {
      const sent = await api.submitVideoForReview(token, saved.id, caption.trim());
      drafts.current.delete(saved.id);
      if (current.current === saved.id) showReview(saved.id, sent);
      refreshListed(video);
      notify.success({
        title: again ? "Sent again" : "Sent for approval",
        message: `“${video.title}” is with Marketing now. You'll get a notification when it's reviewed.`,
      });
    } catch (err) {
      notify.error({
        title: "Could not send it for approval",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
      if (err instanceof ApiError && err.status === 409) void loadReview(saved.id); // its stage changed meanwhile
    } finally {
      setSending(false);
    }
  }

  // A video that changed (scheduled, schedule removed): the lists show it, the open dialogs and the review follow.
  function changed(updated: api.VideoItem) {
    onUpdated([updated]);
    setPreviewing((v) => (v?.id === updated.id ? updated : v));
    setPosting((v) => (v?.id === updated.id ? updated : v));
    if (updated.saved && current.current === updated.saved.id) void loadReview(updated.saved.id);
  }

  function openSchedule(video: api.VideoItem) {
    setScheduling(video);
  }

  async function schedule(whenIst: string) {
    const video = scheduling;
    if (!token || !video?.saved) return;
    setScheduleBusy(true);
    try {
      const updated = await api.scheduleVideo(token, video.saved.id, whenIst);
      changed(updated);
      setScheduling(null);
      const at = updated.saved?.scheduled_for;
      notify.success({
        title: "Scheduled",
        message: `You'll get a reminder to post “${video.title}”${at ? ` on ${formatDateTime(at)}` : ""}.`,
      });
    } catch (err) {
      notify.error({ title: "Could not schedule this video", message: err instanceof ApiError ? err.message : "Please try again." });
    } finally {
      setScheduleBusy(false);
    }
  }

  function openUnschedule(video: api.VideoItem) {
    setUnscheduling(video);
  }

  async function unschedule() {
    const video = unscheduling;
    if (!token || !video?.saved) return;
    setScheduleBusy(true);
    try {
      changed(await api.unscheduleVideo(token, video.saved.id));
      setUnscheduling(null);
      notify.neutral({ title: "Schedule removed", message: `“${video.title}” is ready to post again.` });
    } catch (err) {
      notify.error({ title: "Could not remove the schedule", message: err instanceof ApiError ? err.message : "Please try again." });
    } finally {
      setScheduleBusy(false);
    }
  }

  // The approved caption is read again: the review may have moved on since the Preview read it.
  function openPost(video: api.VideoItem) {
    setPosting(video);
    setPostUrl("");
    focus(video);
    loadLinks(video).catch(() => undefined);
  }

  function closePost() {
    setPosting(null);
  }

  function previewToPost() {
    if (!previewing) return;
    const video = previewing;
    closePreview();
    openPost(video);
  }

  // Download without opening anything: the API sends the MP4 as an attachment, so the page stays.
  async function download(video: api.VideoItem) {
    try {
      const loaded = await loadLinks(video);
      if (!loaded) return;
      window.location.assign(api.apiUrl(loaded.download_url));
      notify.info({
        title: "Download started",
        message: `Your browser is saving “${video.title}”${video.saved ? ` (${savedDetails(video.saved)}, MP4)` : ""}.`,
      });
    } catch (err) {
      notify.error({ title: "Could not download the video", message: err instanceof ApiError ? err.message : "Please try again." });
    }
  }

  // The loaded links, when they belong to this video.
  function linksFor(video: api.VideoItem | null): api.SavedVideoLinks | null {
    return video?.saved && links?.savedId === video.saved.id ? links.links : null;
  }

  async function markPosted() {
    if (!token || !posting?.saved) return;
    setPostBusy(true);
    try {
      const updated = await api.markVideoPosted(token, posting.saved.id, postUrl.trim() || undefined);
      onUpdated([updated]);
      notify.success({ title: "Marked as posted", message: `“${posting.title}” is recorded as posted on LinkedIn.` });
      if (current.current === posting.saved.id) void loadReview(posting.saved.id);
      closePost();
    } catch (err) {
      notify.error({
        title: "Could not mark this as posted",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setPostBusy(false);
    }
  }

  const previewLinks = linksFor(previewing);
  const postLinks = linksFor(posting);
  const retry = (video: api.VideoItem) => () => {
    loadLinks(video).catch(() => undefined);
  };
  const previewSaved = previewing?.saved ?? null;
  const previewReview = review && previewSaved && review.saved_video_id === previewSaved.id ? review : null;
  const postReview = review && posting?.saved && review.saved_video_id === posting.saved.id ? review : null;
  const postable = isPostableStage(postReview?.stage);
  const approvedCaption = postable ? (postReview?.caption?.text ?? "") : "";
  const previewPostable = previewReview && isPostableStage(previewReview.stage) ? previewReview : null;

  let sendButton = null;
  if (previewReview?.stage === "draft" && (previewReview.caption || typing)) {
    const tooLong = caption.length > LINKEDIN_MAX_CHARS;
    sendButton = (
      <Button
        leftSection={<IconSend size={18} stroke={1.75} aria-hidden="true" />}
        loading={sending}
        disabled={!caption.trim() || tooLong || typing || writing || !previewReview.file_ready}
        onClick={sendForApproval}
        title={tooLong ? `Shorten the caption to ${LINKEDIN_MAX_CHARS.toLocaleString("en-IN")} characters first.` : undefined}
      >
        {previewReview.changes_requested ? "Send again" : "Send for approval"}
      </Button>
    );
  }

  const dialogs = (
    <>
      <Modal opened={posting !== null} onClose={() => !postBusy && closePost()} title="Post on LinkedIn" size={600} centered>
        {posting?.saved && (
          <>
            <p className="ui-source-dialog-note">
              The app doesn't post to LinkedIn itself yet. Post “{posting.title}” on LinkedIn with its approved caption,
              then confirm here so everyone knows it's done.
              {postReview?.stage === "scheduled" && postReview.scheduled_for
                ? ` It is scheduled for ${formatDateTime(postReview.scheduled_for)}.`
                : ""}
            </p>
            {reviewError && !postReview ? (
              <Notice
                tone="error"
                action={
                  <Button variant="default" onClick={() => posting.saved && void loadReview(posting.saved.id)}>
                    Retry
                  </Button>
                }
              >
                Couldn't load the approved caption. {reviewError}
              </Notice>
            ) : !postReview ? (
              <div className="ui-sk ui-video-review-sk" aria-hidden="true" />
            ) : !postable ? (
              <Notice tone="warning">
                {postReview.stage === "posted"
                  ? "This video is already posted on LinkedIn."
                  : "This video can be posted once the Director approves its caption. Send it for approval from its Preview."}
              </Notice>
            ) : (
              <div className="ui-video-caption">
                <div className="ui-video-caption-text">
                  <p>{approvedCaption}</p>
                </div>
              </div>
            )}
            <ol className="ui-postnow-steps">
              <li>
                <span>Download the video.</span>
                <DownloadButton links={postLinks} error={linksError} onRetry={retry(posting)} />
              </li>
              <li>
                <span>Copy the approved caption.</span>
                {approvedCaption ? (
                  <CopyCaptionButton value={approvedCaption} label="Copy the approved caption" />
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
            <TextInput
              label="Link to the post"
              description="Optional. Paste it after posting so others can open it."
              placeholder="https://www.linkedin.com/feed/update/…"
              value={postUrl}
              onChange={(e) => setPostUrl(e.currentTarget.value)}
            />
            <div className="ui-dialog-footer">
              <Button variant="default" onClick={closePost} disabled={postBusy}>
                Cancel
              </Button>
              <Button
                loading={postBusy}
                disabled={!postable}
                leftSection={<IconCircleCheck size={18} stroke={1.75} aria-hidden="true" />}
                onClick={markPosted}
              >
                I posted it
              </Button>
            </div>
          </>
        )}
      </Modal>

      <ScheduleDialog
        opened={scheduling !== null}
        busy={scheduleBusy}
        onClose={() => setScheduling(null)}
        onSchedule={(whenIst) => void schedule(whenIst)}
        note={
          <>
            Pick the time you plan to post “{scheduling?.title ?? "this video"}” on LinkedIn. Times are in IST. You and
            whoever saved it get a reminder then; the app doesn't post it by itself.
            {scheduling?.saved?.scheduled_for ? ` It is scheduled for ${formatDateTime(scheduling.saved.scheduled_for)} now.` : ""}
          </>
        }
      />

      <ConfirmDialog
        opened={unscheduling !== null}
        title="Cancel the schedule?"
        confirmLabel="Cancel schedule"
        loading={scheduleBusy}
        onClose={() => !scheduleBusy && setUnscheduling(null)}
        onConfirm={() => void unschedule()}
      >
        “{unscheduling?.title ?? "This video"}” stays approved and goes back to Ready to post. Nothing is deleted.
      </ConfirmDialog>

      <ConfirmDialog
        opened={confirmRewrite}
        title="Write the caption again?"
        confirmLabel="Write again"
        onClose={() => setConfirmRewrite(false)}
        onConfirm={() => {
          setConfirmRewrite(false);
          void writeCaption(true);
        }}
      >
        AI writes a new caption and your edits to this one are replaced.
      </ConfirmDialog>

      <VideoPreviewModal
        opened={previewing !== null}
        title={previewing?.title ?? ""}
        src={previewLinks ? api.apiUrl(previewLinks.preview_url) : null}
        quality={previewSaved ? qualityLabel(previewSaved.resolution) : null}
        loadError={linksError}
        onRetry={() => previewing && retry(previewing)()}
        onClose={closePreview}
        details={
          previewSaved &&
          previewing &&
          [savedDetails(previewSaved), formatDuration(previewing.duration_seconds), previewing.channel]
            .filter(Boolean)
            .join(" · ")
        }
        panel={
          previewSaved?.status === "ready" && (
            <VideoCaptionPanel
              review={previewReview}
              loadError={reviewError}
              onRetryLoad={() => void loadReview(previewSaved.id)}
              caption={caption}
              onCaptionChange={editCaption}
              writing={writing}
              typing={typing}
              writeError={writeError}
              onGenerate={() => void writeCaption(false)}
              onRewrite={rewriteCaption}
              postedAt={previewSaved.posted_at}
              postedBy={previewSaved.posted_by}
            />
          )
        }
        actions={
          previewSaved &&
          previewing && (
            <>
              <DownloadButton links={previewLinks} error={null} onRetry={retry(previewing)} />
              {sendButton}
              {previewPostable?.stage === "scheduled" && (
                <IconButton label="Cancel schedule" onClick={() => openUnschedule(previewing)}>
                  <IconCalendarOff size={18} stroke={1.75} aria-hidden="true" />
                </IconButton>
              )}
              {previewPostable && (
                <Button
                  variant="default"
                  leftSection={<IconCalendarEvent size={18} stroke={1.75} aria-hidden="true" />}
                  onClick={() => openSchedule(previewing)}
                >
                  {previewPostable.stage === "scheduled" ? "Change time" : "Schedule"}
                </Button>
              )}
              {previewPostable && (
                <Button leftSection={<IconBrandLinkedin size={18} stroke={1.75} aria-hidden="true" />} onClick={previewToPost}>
                  Post on LinkedIn
                </Button>
              )}
              {previewReview?.stage === "posted" && previewSaved.post_url && (
                <Button
                  component="a"
                  href={previewSaved.post_url}
                  target="_blank"
                  rel="noreferrer"
                  leftSection={<IconBrandLinkedin size={18} stroke={1.75} aria-hidden="true" />}
                >
                  View post
                </Button>
              )}
            </>
          )
        }
      />
    </>
  );

  return { openPreview, openPost, openSchedule, openUnschedule, download, dialogs };
}
