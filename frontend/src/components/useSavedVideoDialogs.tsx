import { useState } from "react";
import { Button, Modal, TextInput } from "@mantine/core";
import { IconBrandLinkedin, IconCircleCheck } from "@tabler/icons-react";
import * as api from "../api";
import { ApiError } from "../api";
import { formatDuration } from "../lib/format";
import { notify } from "../lib/notify";
import { qualityLabel, savedDetails } from "../lib/savedVideos";
import VideoPreviewModal from "./VideoPreviewModal";
import { DownloadButton } from "./DownloadVideoButton";

// The links that play and download one saved video, once loaded. They work for an hour; reused for 50 minutes.
type LoadedLinks = { savedId: number; links: api.SavedVideoLinks; loadedAt: number };
const LINKS_REUSE_MS = 50 * 60 * 1000;

// What a saved video offers wherever it is listed (the Video Agent's table, the Saved videos page): Preview (plays it
// here), Post on LinkedIn (download, post, confirm) and Download. Render `dialogs` once in the page; `onUpdated` hears
// of videos that changed (posted, or a saved file found missing), to show them in place.
export function useSavedVideoDialogs(token: string | null, onUpdated: (fresh: api.VideoItem[]) => void) {
  const [previewing, setPreviewing] = useState<api.VideoItem | null>(null); // the video playing in Preview
  const [posting, setPosting] = useState<api.VideoItem | null>(null); // the video in the Post on LinkedIn dialog
  const [postUrl, setPostUrl] = useState("");
  const [postBusy, setPostBusy] = useState(false);
  const [links, setLinks] = useState<LoadedLinks | null>(null);
  const [linksError, setLinksError] = useState<string | null>(null);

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

  function openPost(video: api.VideoItem) {
    setPosting(video);
    setPostUrl("");
    loadLinks(video).catch(() => undefined);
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
      const updated = await api.markVideoPosted(token, posting.saved.id, postUrl.trim() || undefined);
      onUpdated([updated]);
      notify.success({ title: "Marked as posted", message: `“${posting.title}” is recorded as posted on LinkedIn.` });
      setPosting(null);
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
        onClose={() => !postBusy && setPosting(null)}
        title="Post on LinkedIn"
        size={560}
        centered
      >
        {posting?.saved && (
          <>
            <p className="ui-source-dialog-note">
              The app doesn't post to LinkedIn itself yet. Download “{posting.title}”, post it on LinkedIn, then confirm
              here so everyone knows it's done.
            </p>
            <ol className="ui-postnow-steps">
              <li>
                <span>Download the video ({savedDetails(posting.saved)}, MP4).</span>
                <DownloadButton links={linksFor(posting)} error={linksError} onRetry={retry(posting)} />
              </li>
              <li>
                <span>Post it on LinkedIn.</span>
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
              <Button variant="default" onClick={() => setPosting(null)} disabled={postBusy}>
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
