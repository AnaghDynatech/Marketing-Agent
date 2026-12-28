import { useEffect, useState } from "react";
import { Button, Modal } from "@mantine/core";
import { IconCheck, IconExternalLink, IconRefresh } from "@tabler/icons-react";
import * as api from "../api";
import { ApiError } from "../api";
import { formatDateTime, formatRelative } from "../lib/format";
import { stageLabel } from "../lib/status";
import ImageLightbox from "./ImageLightbox";
import { VersionPreview, VersionPreviewSkeleton } from "./VersionPreview";
import { Notice } from "./ui/Notice";

// The version a review is about, in a dialog. On the Approvals page the reviewer reads it (the same view as the post
// page) and approves or sends it back from here, without leaving the page. The chat's pending requests card uses it too;
// without those two actions (for someone else's review) it only shows the version.

/** What the dialog needs to know of a review. */
export type ReviewedVersion = Pick<
  api.ApprovalRequestItem,
  "id" | "post_id" | "version_number" | "platform" | "topic_name" | "stage" | "requested_by" | "requested_at"
> & { approve_blocked?: string | null };

/** The backend's desktop "see more" fold, used only if the content settings can't be read. */
const DEFAULT_FOLD_CHARS = 200;

let foldCharsRequest: Promise<number> | null = null;

/** Read once per page load: where LinkedIn folds the post on desktop. */
function desktopFoldChars(): Promise<number> {
  foldCharsRequest ??= api.getContentConfig().then(
    (config) => config.fold_desktop_chars,
    () => {
      foldCharsRequest = null; // try again next time
      return DEFAULT_FOLD_CHARS;
    },
  );
  return foldCharsRequest;
}

type Loaded = { key: string; version: api.ContentVersion | null; foldChars: number; error: string | null };

async function loadVersion(request: ReviewedVersion, key: string): Promise<Loaded> {
  try {
    const [post, foldChars] = await Promise.all([api.getContentPost(request.post_id), desktopFoldChars()]);
    const platform =
      post.platforms.find((p) => p.platform === request.platform) ?? (request.platform ? undefined : post.platforms[0]);
    const version = platform?.versions.find((v) => v.version_number === request.version_number) ?? null;
    return { key, version, foldChars, error: null };
  } catch (err) {
    return {
      key,
      version: null,
      foldChars: DEFAULT_FOLD_CHARS,
      error: err instanceof ApiError ? err.message : "Check your connection and try again.",
    };
  }
}

export function ReviewVersionDialog<R extends ReviewedVersion>({
  request,
  opened,
  waiting = true,
  onClose,
  onApprove,
  onRequestChanges,
}: {
  /** The review to show. The page keeps the last one, so the content stays while the dialog closes. */
  request: R | null;
  opened: boolean;
  /** False once it was reviewed (or withdrawn) since the list was read. */
  waiting?: boolean;
  onClose: () => void;
  /** Both left out: the dialog only shows the version. */
  onApprove?: (request: R) => void;
  onRequestChanges?: (request: R) => void;
}) {
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  // The post opens in full; "see less" folds it like LinkedIn does (remembered for this review only).
  const [foldedFor, setFoldedFor] = useState<number | null>(null);
  const [lightboxSrc, setLightboxSrc] = useState<string | null>(null);

  const r = request;
  const key = r ? `${r.id}:${attempt}` : "";

  useEffect(() => {
    if (!opened || !r) return;
    let cancelled = false;
    loadVersion(r, key).then((result) => {
      if (!cancelled) setLoaded(result);
    });
    return () => {
      cancelled = true;
    };
  }, [opened, r, key]);

  const result = loaded && loaded.key === key ? loaded : null;
  const version = result?.version ?? null;
  const expanded = !r || foldedFor !== r.id;
  const imageSrc = version?.image_url ? api.imageUrl(version.image_url) : null;

  let body;
  if (!result) {
    body = <VersionPreviewSkeleton />;
  } else if (result.error) {
    body = (
      <Notice
        tone="error"
        action={
          <Button
            variant="default"
            leftSection={<IconRefresh size={16} stroke={1.75} aria-hidden="true" />}
            onClick={() => setAttempt((a) => a + 1)}
          >
            Retry
          </Button>
        }
      >
        Couldn't load this version. {result.error}
      </Notice>
    );
  } else if (!version) {
    body = (
      <Notice tone="warning" title={`Version ${r?.version_number} is no longer on this post`}>
        Open the post to see the versions it has now.
      </Notice>
    );
  } else {
    body = (
      <VersionPreview
        version={version}
        foldChars={result.foldChars}
        expanded={expanded}
        onToggleExpand={() => setFoldedFor(expanded ? (r?.id ?? null) : null)}
        onImageClick={imageSrc ? () => setLightboxSrc(imageSrc) : undefined}
      />
    );
  }

  return (
    <>
      <Modal
        opened={opened}
        onClose={onClose}
        title={r ? `${r.topic_name ?? "(topic removed)"} V${r.version_number}` : ""}
        size={600}
        centered
        // Esc closes the image viewer on top first, not both at once.
        closeOnEscape={!lightboxSrc}
        closeButtonProps={{ "aria-label": "Close the preview" }}
      >
        {r && (
          <>
            <p className="ui-dialog-lede">
              Version {r.version_number}
              {r.platform ? ` for ${r.platform}` : ""}, submitted by {r.requested_by}{" "}
              <span title={formatDateTime(r.requested_at)}>{formatRelative(r.requested_at)}</span>.{" "}
              {waiting ? `Waiting for the ${stageLabel(r.stage)} review.` : "It is no longer waiting for a review."}
            </p>

            <div className="ui-review-preview" aria-busy={!result}>
              {body}
            </div>

            <div className="ui-dialog-footer" data-sticky>
              {onApprove && r.approve_blocked && <p className="ui-dialog-footer-note">{r.approve_blocked}</p>}
              <Button
                component="a"
                href={`/content/posts/${r.post_id}`}
                target="_blank"
                rel="noopener"
                variant="default"
                leftSection={<IconExternalLink size={18} stroke={1.75} aria-hidden="true" />}
              >
                Open the post
                <span className="sr-only"> (opens in a new tab)</span>
              </Button>
              {onRequestChanges && (
                <Button variant="default" onClick={() => onRequestChanges(r)}>
                  Request changes
                </Button>
              )}
              {onApprove && (
                <Button
                  leftSection={<IconCheck size={18} stroke={1.75} aria-hidden="true" />}
                  disabled={!!r.approve_blocked}
                  onClick={() => onApprove(r)}
                >
                  Approve
                </Button>
              )}
            </div>
          </>
        )}
      </Modal>
      <ImageLightbox src={lightboxSrc} onClose={() => setLightboxSrc(null)} />
    </>
  );
}
