import { useEffect, useRef, useState } from "react";
import { Button, Input, Modal, Textarea, TextInput } from "@mantine/core";
import { IconBrandLinkedin, IconCircleCheck, IconRefresh, IconSparkles } from "@tabler/icons-react";
import * as api from "../api";
import { ApiError } from "../api";
import { formatDuration } from "../lib/format";
import { notify } from "../lib/notify";
import { qualityLabel, savedDetails } from "../lib/savedVideos";
import VideoPreviewModal from "./VideoPreviewModal";
import { DownloadButton } from "./DownloadVideoButton";
import { ConfirmDialog } from "./ui/ConfirmDialog";
import { Notice } from "./ui/Notice";

// The links that play and download one saved video, once loaded. They work for an hour; reused for 50 minutes.
type LoadedLinks = { savedId: number; links: api.SavedVideoLinks; loadedAt: number };
const LINKS_REUSE_MS = 50 * 60 * 1000;
const LINKEDIN_MAX_CHARS = 3000; // LinkedIn's limit for a post's text
const TYPE_TICK_MS = 40; // a new caption types itself into the box over about TYPE_TICKS * TYPE_TICK_MS
const TYPE_TICKS = 45;

// What a saved video offers wherever it is listed (the Video Agent's table, the Saved videos page): Preview (plays it
// here), Post on LinkedIn (caption, confirm) and Download. Render `dialogs` once in the page; `onUpdated` hears of
// videos that changed (posted, or a saved file found missing), to show them in place. The Post dialog offers a caption
// written by AI from the video's transcript (written once, then kept; Write again writes a new one): while AI writes
// it the box says so, and a new caption types itself in.
export function useSavedVideoDialogs(token: string | null, onUpdated: (fresh: api.VideoItem[]) => void) {
  const [previewing, setPreviewing] = useState<api.VideoItem | null>(null); // the video playing in Preview
  const [posting, setPosting] = useState<api.VideoItem | null>(null); // the video in the Post on LinkedIn dialog
  const [postUrl, setPostUrl] = useState("");
  const [postBusy, setPostBusy] = useState(false);
  const [links, setLinks] = useState<LoadedLinks | null>(null);
  const [linksError, setLinksError] = useState<string | null>(null);
  const [caption, setCaption] = useState(""); // the caption box: AI's caption, as the person edits it
  const [captionInfo, setCaptionInfo] = useState<api.VideoCaption | null>(null); // the caption as AI wrote it
  const [captionBusy, setCaptionBusy] = useState(false);
  const [captionError, setCaptionError] = useState<string | null>(null);
  const [confirmRewrite, setConfirmRewrite] = useState(false);
  const [typing, setTyping] = useState(false); // a new caption is typing itself into the box
  const captionFor = useRef<number | null>(null); // the saved video whose caption is being loaded
  const typingTimer = useRef<number | null>(null);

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

  function openPreview(video: api.VideoItem) {
    setPreviewing(video);
    loadLinks(video).catch(() => undefined);
  }

  // The caption written before, or a new one (AI writes it from the stored transcript; seconds). A late answer for
  // another video, or for a closed dialog, is dropped.
  async function loadCaption(video: api.VideoItem, rewrite = false) {
    const saved = video.saved;
    if (!token || !saved) return;
    captionFor.current = saved.id;
    stopTyping();
    setCaptionBusy(true);
    setCaptionError(null);
    try {
      const written = await api.getVideoCaption(token, saved.id, rewrite);
      if (captionFor.current !== saved.id) return;
      setCaptionInfo(written);
      if (written.fresh) typeOut(written.text);
      else setCaption(written.text);
    } catch (err) {
      if (captionFor.current !== saved.id) return;
      setCaptionError(err instanceof ApiError ? err.message : "The caption couldn't be loaded. Please try again.");
    } finally {
      if (captionFor.current === saved.id) setCaptionBusy(false);
    }
  }

  function openPost(video: api.VideoItem) {
    setPosting(video);
    setPostUrl("");
    setCaption("");
    setCaptionInfo(null);
    setCaptionError(null);
    loadCaption(video);
  }

  function closePost() {
    captionFor.current = null;
    stopTyping();
    setCaptionBusy(false);
    setPosting(null);
  }

  // Write again replaces the box; when the person has edited it, they confirm first.
  function rewriteCaption() {
    if (!posting) return;
    if (captionInfo && caption.trim() && caption !== captionInfo.text) {
      setConfirmRewrite(true);
      return;
    }
    loadCaption(posting, true);
  }

  function previewToPost() {
    if (!previewing) return;
    const video = previewing;
    setPreviewing(null);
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
      const updated = await api.markVideoPosted(
        token,
        posting.saved.id,
        postUrl.trim() || undefined,
        caption.trim() || undefined,
      );
      onUpdated([updated]);
      notify.success({ title: "Marked as posted", message: `“${posting.title}” is recorded as posted on LinkedIn.` });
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
  const retry = (video: api.VideoItem) => () => {
    loadLinks(video).catch(() => undefined);
  };

  const dialogs = (
    <>
      <Modal
        opened={posting !== null}
        onClose={() => !postBusy && closePost()}
        title="Post on LinkedIn"
        size={640}
        centered
      >
        {posting?.saved && (
          <>
            <p className="ui-source-dialog-note">
              The app doesn't post to LinkedIn itself yet. Post “{posting.title}” on LinkedIn with the caption below,
              then confirm here so everyone knows it's done.
            </p>
            <div className="ui-video-caption">
              {captionError && (
                <Notice
                  tone="error"
                  action={
                    <Button variant="default" onClick={() => loadCaption(posting)}>
                      Try again
                    </Button>
                  }
                >
                  {captionError}
                </Notice>
              )}
              <Input.Wrapper
                id="video-caption"
                label="Caption for LinkedIn"
                description={
                  captionBusy
                    ? "AI reads what is said in the video and writes the caption. This can take up to a minute."
                    : (captionInfo?.note ?? "Write the caption for the post.")
                }
              >
                {captionBusy ? (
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
                ) : (
                  <Textarea
                    id="video-caption"
                    placeholder="Write the caption for the post."
                    autosize
                    minRows={9}
                    maxRows={16}
                    value={caption}
                    readOnly={typing}
                    aria-busy={typing || undefined}
                    onChange={(e) => setCaption(e.currentTarget.value)}
                  />
                )}
              </Input.Wrapper>
              <div className="ui-video-caption-meta">
                <span data-over={caption.length > LINKEDIN_MAX_CHARS || undefined}>
                  {caption.length.toLocaleString("en-IN")} of {LINKEDIN_MAX_CHARS.toLocaleString("en-IN")} characters
                </span>
                <Button
                  variant="default"
                  size="sm"
                  disabled={captionBusy || typing}
                  onClick={rewriteCaption}
                  leftSection={
                    captionBusy || typing ? (
                      <IconSparkles size={16} stroke={1.75} aria-hidden="true" />
                    ) : (
                      <IconRefresh size={16} stroke={1.75} aria-hidden="true" />
                    )
                  }
                >
                  {captionBusy || typing ? "Writing…" : "Write again"}
                </Button>
              </div>
            </div>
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
                leftSection={<IconCircleCheck size={18} stroke={1.75} aria-hidden="true" />}
                onClick={markPosted}
              >
                I posted it
              </Button>
            </div>
          </>
        )}
      </Modal>

      <ConfirmDialog
        opened={confirmRewrite}
        title="Write the caption again?"
        confirmLabel="Write again"
        onClose={() => setConfirmRewrite(false)}
        onConfirm={() => {
          setConfirmRewrite(false);
          if (posting) loadCaption(posting, true);
        }}
      >
        AI writes a new caption and your edits to this one are replaced.
      </ConfirmDialog>

      <VideoPreviewModal
        opened={previewing !== null}
        title={previewing?.title ?? ""}
        src={previewLinks ? api.apiUrl(previewLinks.preview_url) : null}
        quality={previewing?.saved ? qualityLabel(previewing.saved.resolution) : null}
        loadError={linksError}
        onRetry={() => previewing && retry(previewing)()}
        onClose={() => setPreviewing(null)}
        details={
          previewing?.saved &&
          [savedDetails(previewing.saved), formatDuration(previewing.duration_seconds), previewing.channel]
            .filter(Boolean)
            .join(" · ")
        }
        actions={
          previewing?.saved && (
            <>
              <DownloadButton links={previewLinks} error={null} onRetry={retry(previewing)} />
              {previewing.saved.posted_at ? (
                previewing.saved.post_url && (
                  <Button
                    component="a"
                    href={previewing.saved.post_url}
                    target="_blank"
                    rel="noreferrer"
                    leftSection={<IconBrandLinkedin size={18} stroke={1.75} aria-hidden="true" />}
                  >
                    View post
                  </Button>
                )
              ) : (
                <Button leftSection={<IconBrandLinkedin size={18} stroke={1.75} aria-hidden="true" />} onClick={previewToPost}>
                  Post on LinkedIn
                </Button>
              )}
            </>
          )
        }
      />
    </>
  );

  return { openPreview, openPost, download, dialogs };
}
