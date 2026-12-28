import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@mantine/core";
import { IconBrandLinkedin, IconCalendarEvent, IconCalendarOff, IconCheck, IconLinkOff, IconSend } from "@tabler/icons-react";
import * as api from "../api";
import { ApiError } from "../api";
import { useAuth } from "../auth/AuthContext";
import { formatDateTime, formatDuration } from "../lib/format";
import { notify } from "../lib/notify";
import { isPostableStage, qualityLabel, savedDetails } from "../lib/savedVideos";
import { canRemoveFromLinkedIn } from "../lib/status";
import VideoPreviewModal from "./VideoPreviewModal";
import { DownloadButton } from "./DownloadVideoButton";
import { MarkedCaption, NotInVideoNotice } from "./NotInVideo";
import { ScheduleDialog } from "./ScheduleDialog";
import { LINKEDIN_MAX_CHARS, VideoCaptionPanel } from "./VideoCaptionPanel";
import { VideoPostDialog } from "./VideoPostDialog";
import type { ReviewDecision, ReviewSubject } from "./useReviewDecision";
import { ConfirmDialog } from "./ui/ConfirmDialog";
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
// Preview (plays it here, with its LinkedIn caption), Send for approval (shows the caption and asks), Schedule and Post on LinkedIn (once the Director approved the
// caption, as for an approved post), Remove from LinkedIn (Marketing Head, Director, Admin) and Download. Render
// `dialogs` once in the page; `onUpdated` hears of videos that changed (sent for approval, scheduled, posted, removed,
// or a saved file found missing), to show them in place.
//
// In the Preview, AI writes the caption from the video's transcript (Generate caption; Write again writes a new one),
// and changes it the way the person asks in their own words ("Tell AI what to change"); Undo puts back the text before.
// The person edits it (their edit is saved when they close the Preview) and sends it for approval: Marketing, then the Director. While it is reviewed the caption is
// read-only; a reviewer can send it back with a comment. Once approved, Post on LinkedIn publishes it from the app
// after a "Post on LinkedIn now?" question (VideoPostDialog: the upload runs on the server for a few minutes), or
// walks the person through posting it by hand; Schedule sets an IST time at which the app posts it by itself.
//
// With `decision` (the chat), the Preview of a video waiting for the person's own review also offers Approve and
// Request changes.
export function useSavedVideoDialogs(
  token: string | null,
  onUpdated: (fresh: api.VideoItem[]) => void,
  decision?: ReviewDecision,
) {
  const { user } = useAuth();
  const mayRemove = canRemoveFromLinkedIn(user?.role);
  const [previewing, setPreviewing] = useState<api.VideoItem | null>(null); // the video playing in Preview
  const [posting, setPosting] = useState<api.VideoItem | null>(null); // the video in the Post on LinkedIn dialog
  const [linkedin, setLinkedin] = useState<api.LinkedInStatus | null>(null); // whether the app can post, and as whom
  const [removing, setRemoving] = useState<api.VideoItem | null>(null); // asked to take it off LinkedIn
  const [removeBusy, setRemoveBusy] = useState(false);
  const [links, setLinks] = useState<LoadedLinks | null>(null);
  const [linksError, setLinksError] = useState<string | null>(null);

  const [review, setReview] = useState<api.VideoReview | null>(null); // of the video open in Preview or Post
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [caption, setCaption] = useState(""); // the caption box of a draft, as the person edits it
  const [writing, setWriting] = useState(false); // AI is writing the caption
  const [writeError, setWriteError] = useState<string | null>(null);
  const [ask, setAsk] = useState(""); // what the person wants AI to write or change, in their words
  const [couldNot, setCouldNot] = useState<string | null>(null); // the part of it AI left out, and why
  const [typing, setTyping] = useState(false); // a new caption is typing itself into the box
  const [confirmRewrite, setConfirmRewrite] = useState(false);
  const [sending, setSending] = useState(false);
  const [asking, setAsking] = useState<api.VideoItem | null>(null); // asked to send it for approval, outside the Preview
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

  // Whether the app can post to LinkedIn now, and as whom (the dialogs' wording). Read when a dialog needs it.
  function loadLinkedIn() {
    if (!token) return;
    api
      .linkedinStatus(token)
      .then(setLinkedin)
      .catch(() => setLinkedin(null));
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
      setAsk("");
      setCouldNot(null);
    }
    current.current = saved.id;
    if (saved.status === "ready") void loadReview(saved.id);
  }

  function openPreview(video: api.VideoItem) {
    setPreviewing(video);
    focus(video);
    loadLinks(video).catch(() => undefined);
  }

  // Closing the Preview keeps the person's own edit of the caption, so it is there next time, also in the chat.
  function keepEdit() {
    const video = previewing;
    const savedId = video?.saved?.id;
    const written = review?.caption;
    if (!token || !video || savedId === undefined || review?.saved_video_id !== savedId || review.stage !== "draft") return;
    if (!written || typing || writing || sending || !caption.trim() || caption.trim() === written.text.trim()) return;
    api
      .saveVideoCaption(token, savedId, caption)
      .then((kept) => {
        drafts.current.delete(savedId);
        setReview((r) => (r && r.saved_video_id === savedId ? { ...r, caption: { ...kept, source: "ai" } } : r));
        refreshListed(video); // a list that shows the caption reads it again
      })
      .catch((err) =>
        notify.error({
          title: "Could not save your caption edit",
          message: `${err instanceof ApiError ? err.message : "Please try again."} It stays here until you leave this page.`,
        }),
      );
  }

  function closePreview() {
    keepEdit();
    stopTyping();
    setPreviewing(null);
  }

  // Generate caption (none yet), a change the person asks for, or Write again: AI writes it from the stored transcript
  // (seconds), to fit what they asked. A late answer for another video is dropped.
  async function writeCaption(rewrite: boolean, request = "") {
    const video = previewing;
    const saved = video?.saved;
    if (!token || !video || !saved || !review) return;
    const savedId = saved.id;
    stopTyping();
    setWriting(true);
    setWriteError(null);
    setCouldNot(null);
    try {
      const written = await api.getVideoCaption(token, savedId, rewrite, {
        request: request.trim() || undefined,
        current: caption.trim() || undefined,
      });
      refreshListed(video); // a list that shows the caption reads it again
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
                previous: written.previous,
                not_in_video: written.not_in_video,
              },
            }
          : r,
      );
      setCouldNot(written.could_not);
      if (request) setAsk("");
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

  // Undo puts back the text before AI's last change, in the box: it is kept like any other edit.
  function undoCaption() {
    const before = review?.caption?.previous;
    if (!before) return;
    setCouldNot(null);
    editCaption(before);
  }

  function editCaption(text: string) {
    setCaption(text);
    const savedId = previewing?.saved?.id;
    if (savedId !== undefined) drafts.current.set(savedId, { text, base: review?.caption?.text ?? "" });
  }

  // Send for approval without opening the Preview: the caption is read again, shown, and sent as it is once they confirm.
  function openSend(video: api.VideoItem) {
    setAsking(video);
    focus(video);
    setReview(null); // one read before may be old: the caption can have changed in the chat since
  }

  async function sendForApproval(video: api.VideoItem | null) {
    const saved = video?.saved;
    if (!token || !video || !saved) return;
    const again = review?.changes_requested ?? false;
    setSending(true);
    try {
      const sent = await api.submitVideoForReview(token, saved.id, caption.trim());
      drafts.current.delete(saved.id);
      if (current.current === saved.id) showReview(saved.id, sent);
      refreshListed(video);
      setAsking(null);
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

  // A video that changed (scheduled, schedule removed, posted, removed): the lists show it, the open dialogs and the
  // review follow.
  function changed(updated: api.VideoItem) {
    onUpdated([updated]);
    setPreviewing((v) => (v?.id === updated.id ? updated : v));
    setPosting((v) => (v?.id === updated.id ? updated : v));
    if (updated.saved && current.current === updated.saved.id) void loadReview(updated.saved.id);
  }

  // The Post on LinkedIn dialog checks back every few seconds while LinkedIn takes the video: the lists follow, and
  // the review is read again only once it is posted.
  const onUpdatedRef = useRef(onUpdated);
  useEffect(() => {
    onUpdatedRef.current = onUpdated;
  });
  const postChanged = useCallback((updated: api.VideoItem) => {
    onUpdatedRef.current([updated]);
    setPreviewing((v) => (v?.id === updated.id ? updated : v));
    setPosting((v) => (v?.id === updated.id ? updated : v));
  }, []);
  const closePost = useCallback(() => setPosting(null), []);

  function openSchedule(video: api.VideoItem) {
    setScheduling(video);
    loadLinkedIn();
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
        message: updated.saved?.auto_publish
          ? `“${video.title}” will be posted on LinkedIn${at ? ` on ${formatDateTime(at)}` : ""}.`
          : `You'll get a reminder to post “${video.title}”${at ? ` on ${formatDateTime(at)}` : ""}.`,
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
    focus(video);
    loadLinkedIn();
    loadLinks(video).catch(() => undefined);
  }

  // Remove from LinkedIn (or Move back, for one posted by hand) asks first.
  function openRemove(video: api.VideoItem) {
    setRemoving(video);
    loadLinkedIn();
  }

  async function removeFromLinkedIn() {
    const video = removing;
    if (!token || !video?.saved) return;
    setRemoveBusy(true);
    try {
      const done = await api.removeVideoFromLinkedIn(token, video.saved.id, !video.saved.removable_on_linkedin);
      changed(done.video);
      setRemoving(null);
      if (done.state === "removed") {
        notify.success({ title: "Removed from LinkedIn", message: `“${video.title}” is back in Ready to post.` });
      } else {
        notify.neutral({
          title: "Moved back to Ready to post",
          message: `Delete “${video.title}” on LinkedIn yourself if it's still there.`,
        });
      }
    } catch (err) {
      notify.error({
        title: video.saved.removable_on_linkedin ? "Could not remove it from LinkedIn" : "Could not move it back",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setRemoveBusy(false);
    }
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

  const previewLinks = linksFor(previewing);
  const postLinks = linksFor(posting);
  const retry = (video: api.VideoItem) => () => {
    loadLinks(video).catch(() => undefined);
  };
  const previewSaved = previewing?.saved ?? null;
  const previewReview = review && previewSaved && review.saved_video_id === previewSaved.id ? review : null;
  const postReview = review && posting?.saved && review.saved_video_id === posting.saved.id ? review : null;
  const askReview = review && asking?.saved && review.saved_video_id === asking.saved.id ? review : null;
  const askable = askReview?.stage === "draft" && askReview.file_ready;
  const askTooLong = caption.length > LINKEDIN_MAX_CHARS;
  const previewPostable = previewReview && isPostableStage(previewReview.stage) ? previewReview : null;

  // The review that waits for this person, of the video in the Preview.
  const openStep = previewReview?.history[0];
  const deciding: ReviewSubject | null =
    decision && previewing && previewReview && openStep?.status === "pending" && decision.mayReview(openStep.stage)
      ? {
          kind: "video",
          id: openStep.id,
          stage: openStep.stage,
          name: previewing.title,
          requested_by: openStep.requested_by,
          caption: previewReview.caption?.text ?? "",
          not_in_video: previewReview.caption?.not_in_video,
        }
      : null;

  let sendButton = null;
  if (previewReview?.stage === "draft" && (previewReview.caption || typing)) {
    const tooLong = caption.length > LINKEDIN_MAX_CHARS;
    sendButton = (
      <Button
        leftSection={<IconSend size={18} stroke={1.75} aria-hidden="true" />}
        loading={sending}
        disabled={!caption.trim() || tooLong || typing || writing || !previewReview.file_ready}
        onClick={() => void sendForApproval(previewing)}
        title={tooLong ? `Shorten the caption to ${LINKEDIN_MAX_CHARS.toLocaleString("en-IN")} characters first.` : undefined}
      >
        {previewReview.changes_requested ? "Send again" : "Send for approval"}
      </Button>
    );
  }

  const removePlace =
    linkedin?.target === "page"
      ? "the company page"
      : linkedin?.author_name
        ? `${linkedin.author_name}'s LinkedIn profile`
        : "LinkedIn";

  const dialogs = (
    <>
      {posting?.saved && (
        <VideoPostDialog
          key={posting.saved.id}
          video={posting}
          token={token}
          linkedin={linkedin}
          review={postReview}
          reviewError={reviewError}
          onRetryReview={() => posting.saved && void loadReview(posting.saved.id)}
          links={postLinks}
          linksError={linksError}
          onRetryLinks={retry(posting)}
          onClose={closePost}
          onChanged={postChanged}
        />
      )}

      <ConfirmDialog
        opened={asking !== null}
        title={askReview?.changes_requested ? "Send it for approval again?" : "Send for approval?"}
        confirmLabel={askReview?.changes_requested ? "Send again" : "Send for approval"}
        loading={sending}
        confirmDisabled={!askable || !caption.trim() || askTooLong}
        onClose={() => !sending && setAsking(null)}
        onConfirm={() => void sendForApproval(asking)}
        details={
          <div className="ui-video-send">
            {askReview ? (
              askReview.stage !== "draft" ? (
                <Notice tone="info">{askReview.caption_locked ?? "This video is already sent."}</Notice>
              ) : !askReview.file_ready ? (
                <Notice tone="warning">The video's file isn't saved. Save it again, then send it for approval.</Notice>
              ) : !caption.trim() ? (
                <Notice tone="warning">There is no caption yet. Write it first, then send the video for approval.</Notice>
              ) : (
                <>
                  <div className="ui-video-caption-text">
                    <MarkedCaption text={caption} marks={askReview.caption?.not_in_video} />
                  </div>
                  <NotInVideoNotice text={caption} marks={askReview.caption?.not_in_video} before="send" />
                  {askTooLong && (
                    <Notice tone="warning">
                      Shorten the caption to {LINKEDIN_MAX_CHARS.toLocaleString("en-IN")} characters first.
                    </Notice>
                  )}
                </>
              )
            ) : reviewError ? (
              <Notice
                tone="error"
                action={
                  <Button variant="default" onClick={() => asking?.saved && void loadReview(asking.saved.id)}>
                    Retry
                  </Button>
                }
              >
                Couldn't load the caption. {reviewError}
              </Notice>
            ) : (
              <div className="ui-sk ui-video-review-sk" aria-hidden="true" />
            )}
          </div>
        }
      >
        “{asking?.title ?? "This video"}” goes to Marketing with the caption below, then to the Director. The caption
        can't change while it is reviewed.
      </ConfirmDialog>

      <ScheduleDialog
        opened={scheduling !== null}
        busy={scheduleBusy}
        onClose={() => setScheduling(null)}
        onSchedule={(whenIst) => void schedule(whenIst)}
        note={
          <>
            {linkedin?.configured ? (
              <>
                Pick when to post “{scheduling?.title ?? "this video"}” on LinkedIn. Times are in IST. At that time the
                app posts it by itself, as{" "}
                {linkedin.target === "page" ? "the company page" : (linkedin.author_name ?? "the profile in backend/.env")}, and
                you and whoever saved it are told. If it can't, you both get a reminder instead.
              </>
            ) : (
              <>
                Pick the time you plan to post “{scheduling?.title ?? "this video"}” on LinkedIn. Times are in IST. You
                and whoever saved it get a reminder then.
              </>
            )}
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
        opened={removing !== null}
        title={removing?.saved?.removable_on_linkedin ? "Remove from LinkedIn?" : "Move back to Ready to post?"}
        confirmLabel={removing?.saved?.removable_on_linkedin ? "Remove from LinkedIn" : "Move back"}
        danger
        loading={removeBusy}
        onClose={() => !removeBusy && setRemoving(null)}
        onConfirm={() => void removeFromLinkedIn()}
      >
        {removing?.saved?.removable_on_linkedin
          ? `The video “${removing.title}” is deleted from ${removePlace}, with its likes and comments. In the app it goes back to Ready to post, so it can be posted or scheduled again.`
          : `The app can't delete “${removing?.title ?? "this video"}” on LinkedIn: it was posted by hand, so the app doesn't know which post it is. Delete it on LinkedIn yourself. This only moves it back to Ready to post in the app.`}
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
              ask={ask}
              onAskChange={setAsk}
              couldNot={couldNot}
              onGenerate={() => void writeCaption(false, ask)}
              onChangeWithAi={() => void writeCaption(false, ask)}
              onUndo={undoCaption}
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
              {decision && deciding && (
                <>
                  <Button
                    variant="default"
                    onClick={() => {
                      closePreview();
                      decision.requestChanges(deciding);
                    }}
                  >
                    Request changes
                  </Button>
                  <Button
                    leftSection={<IconCheck size={18} stroke={1.75} aria-hidden="true" />}
                    onClick={() => {
                      closePreview();
                      decision.approve(deciding);
                    }}
                  >
                    Approve
                  </Button>
                </>
              )}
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
              {previewReview?.stage === "posted" && mayRemove && (
                <Button
                  variant="danger"
                  leftSection={<IconLinkOff size={18} stroke={1.75} aria-hidden="true" />}
                  onClick={() => openRemove(previewing)}
                >
                  {previewSaved.removable_on_linkedin ? "Remove from LinkedIn" : "Move back"}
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

  return { openPreview, openPost, openSend, openSchedule, openUnschedule, openRemove, download, mayRemove, dialogs };
}
