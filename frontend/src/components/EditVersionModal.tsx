import { useEffect, useState } from "react";
import { Button, Modal, TagsInput, Textarea, Tooltip } from "@mantine/core";
import { IconBrush, IconDeviceFloppy, IconExternalLink, IconPlus } from "@tabler/icons-react";
import * as api from "../api";
import { storeCanvasLayers } from "../lib/canvasLayers";

interface Props {
  opened: boolean;
  onClose: () => void;
  version: api.ContentVersion | null;
  submitting: boolean;
  postId: number;
  platform?: string;
  /** Save caption + hashtags as a NEW version (the source version is kept). */
  onManualSubmit: (fields: api.ManualEditFields, regenerateImage: boolean, staged: api.StagedImage | null) => void;
  /** Save hashtag-only changes onto THIS version (keeps its image). */
  onSaveInPlace: (hashtags: string[]) => void;
}

// The caption without the trailing source-link line that captions written before 21 Dec 2026 have. New captions carry
// no link (Marketing's guidelines: it can go in the post's first comment), so an edit drops it.
function captionBody(caption: string): string {
  const lines = caption.split("\n");
  const last = [...lines].reverse().find((l) => l.trim() !== "");
  return last && /^https?:\/\/\S+$/.test(last.trim())
    ? lines.slice(0, lines.lastIndexOf(last)).join("\n").replace(/\n+$/, "")
    : caption;
}

const stripHash = (tags: string[]) => tags.map((t) => t.trim().replace(/^#+/, "")).filter(Boolean);
const sameTags = (a: string[], b: string[]) =>
  a.length === b.length && a.every((t, i) => t.toLowerCase() === b[i].toLowerCase());

export default function EditVersionModal({
  opened,
  onClose,
  version,
  submitting,
  postId,
  platform,
  onManualSubmit,
  onSaveInPlace,
}: Props) {
  const [caption, setCaption] = useState("");
  const [hashtags, setHashtags] = useState<string[]>([]);

  useEffect(() => {
    if (version && opened) {
      setCaption(captionBody(version.caption));
      setHashtags(stripHash(version.hashtags));
    }
  }, [version, opened]);

  if (!version) return null;

  const n = version.version_number;
  const originalCaption = captionBody(version.caption);
  const captionChanged = caption.trim() !== originalCaption.trim();
  const hashtagsChanged = !sameTags(stripHash(hashtags), stripHash(version.hashtags));
  const changed = captionChanged || hashtagsChanged;
  const hashtagsOnly = hashtagsChanged && !captionChanged;
  const lockedReason = version.pending_approval
    ? `Version ${n} is in review, so changes are saved as a new version.`
    : version.is_chosen
      ? `Version ${n} is requested for approval, so changes are saved as a new version.`
      : null;
  const canOpenCanvas = !!version.image_url;

  let footerHint: string;
  if (!changed) footerHint = "Change the caption or hashtags to save.";
  else if (hashtagsOnly && !lockedReason)
    footerHint = `Keep the change on version ${n}, or save it as a new version (new versions start without an image).`;
  else if (hashtagsOnly && lockedReason) footerHint = lockedReason;
  else footerHint = "Caption changes are saved as a new version. New versions start without an image.";

  // The canvas editor runs in its own browser window, not a modal-on-modal. It saves a
  // new version itself once the user confirms there, then tells ContentPostDetail (via
  // postMessage, handled there) to refresh and close this dialog.
  function openCanvasWindow() {
    if (!version?.image_url) return;
    const link = version.image_url.replace(/^\/content\/images\//, "");
    const url = api.imageUrl(version.image_url);
    const params = new URLSearchParams({
      postId: String(postId),
      imageLink: link,
      imageUrl: url,
      version: String(version.version_number),
    });
    if (platform) params.set("platform", platform);

    if (version.background_image_link && version.image_layers && version.image_layers.length > 0) {
      params.set("backgroundImageLink", version.background_image_link);
      const key = storeCanvasLayers(postId, version.version_number, version.image_layers);
      if (key) params.set("layersKey", key);
      else params.set("layers", JSON.stringify(version.image_layers));
    }

    const win = window.open(
      `/canvas-edit?${params.toString()}`,
      `canvas-edit-${postId}-${version.version_number}`,
      "width=1400,height=900",
    );
    win?.focus();
  }

  return (
    <Modal opened={opened} onClose={onClose} title={`Edit version ${n}`} size={640} centered>
      <div className="ui-edit-version">
        <section className="ui-edit-canvas" aria-label="Image">
          <span className="ui-edit-canvas-icon" aria-hidden="true">
            <IconBrush size={18} stroke={1.75} />
          </span>
          <div className="ui-edit-canvas-text">
            <p className="ui-edit-canvas-title">Edit the image in Canvas</p>
            <p className="ui-edit-canvas-desc">Opens in a new window. Saving there adds a new version.</p>
          </div>
          <Tooltip label="This version has no image yet" disabled={canOpenCanvas}>
            <span>
              <Button
                variant="default"
                rightSection={<IconExternalLink size={16} stroke={1.75} aria-hidden="true" />}
                onClick={openCanvasWindow}
                disabled={!canOpenCanvas}
              >
                Open Canvas
              </Button>
            </span>
          </Tooltip>
        </section>

        <div className="ui-counted">
          <Textarea
            label="Caption"
            autosize
            minRows={6}
            maxRows={14}
            value={caption}
            onChange={(e) => setCaption(e.currentTarget.value)}
            data-autofocus
          />
          <span className="ui-field-count" aria-hidden="true">
            {caption.length.toLocaleString("en-IN")}
          </span>
        </div>

        <TagsInput
          label="Hashtags"
          description="Press Enter or comma to add one. The # is added for you."
          value={hashtags}
          onChange={(tags) => setHashtags(stripHash(tags))}
          splitChars={[",", " "]}
          clearable
        />
      </div>

      <div className="ui-edit-footer">
        <p className="ui-edit-footer-hint" aria-live="polite">
          {footerHint}
        </p>
        <div className="ui-edit-footer-actions">
          <Button variant="default" onClick={onClose}>
            Cancel
          </Button>
          {hashtagsOnly && (
            <Tooltip label={lockedReason ?? `Updates version ${n}; its image stays`} multiline w={240}>
              <span>
                <Button
                  variant="default"
                  leftSection={<IconDeviceFloppy size={18} stroke={1.75} aria-hidden="true" />}
                  disabled={!!lockedReason}
                  loading={submitting}
                  onClick={() => onSaveInPlace(stripHash(hashtags))}
                >
                  Save to version {n}
                </Button>
              </span>
            </Tooltip>
          )}
          <Button
            leftSection={<IconPlus size={18} stroke={1.75} aria-hidden="true" />}
            loading={submitting}
            disabled={!changed || !caption.trim()}
            onClick={() => onManualSubmit({ caption, hashtags: stripHash(hashtags) }, false, null)}
          >
            Save as new version
          </Button>
        </div>
      </div>
    </Modal>
  );
}
