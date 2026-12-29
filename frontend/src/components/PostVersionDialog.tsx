import { useEffect, useState, type ReactNode } from "react";
import { Button, Modal } from "@mantine/core";
import { IconRefresh } from "@tabler/icons-react";
import * as api from "../api";
import { ApiError } from "../api";
import ImageLightbox from "./ImageLightbox";
import { VersionPreview, VersionPreviewSkeleton } from "./VersionPreview";
import { Notice } from "./ui/Notice";

// One version of a post in a dialog, as it looks on LinkedIn. Who opens it says what is known about it (`lede`) and
// what can be done with it (`footer`): the reviews (ReviewVersionDialog) and the chat's posts card (PostListCard).

export interface ShownVersion {
  /** Tells one opening from another: the version is read again when it changes. */
  key: string;
  postId: number;
  versionNumber: number | null;
  platform: string | null;
}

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

type Loaded = {
  key: string;
  version: api.ContentVersion | null;
  foldChars: number;
  error: string | null;
  /** Shown from the browser's copy: the server has not answered yet. */
  copy?: boolean;
};

function findVersion(post: api.ContentPostDetail, versionNumber: number | null, platformName: string | null) {
  const platform =
    post.platforms.find((p) => p.platform === platformName) ?? (platformName ? undefined : post.platforms[0]);
  return platform?.versions.find((v) => v.version_number === versionNumber) ?? null;
}

/** The version from the browser's copy of the post; null when there is none, or it doesn't have the version. */
function peekVersion(postId: number, versionNumber: number | null, platformName: string | null, key: string): Loaded | null {
  const post = api.peekContentPost(postId)?.data;
  const version = post ? findVersion(post, versionNumber, platformName) : null;
  const foldChars = api.peekContentConfig()?.data.fold_desktop_chars ?? DEFAULT_FOLD_CHARS;
  return version && { key, version, foldChars, error: null, copy: true };
}

async function loadVersion(
  postId: number,
  versionNumber: number | null,
  platformName: string | null,
  key: string,
): Promise<Loaded> {
  try {
    const [post, foldChars] = await Promise.all([api.getContentPost(postId), desktopFoldChars()]);
    return { key, version: findVersion(post, versionNumber, platformName), foldChars, error: null };
  } catch (err) {
    return {
      key,
      version: null,
      foldChars: DEFAULT_FOLD_CHARS,
      error: err instanceof ApiError ? err.message : "Check your connection and try again.",
    };
  }
}

export function PostVersionDialog({
  shown,
  opened,
  title,
  lede,
  footer,
  onClose,
}: {
  /** The version to show. Whoever opens it keeps the last one, so the content stays while the dialog closes. */
  shown: ShownVersion | null;
  opened: boolean;
  title: string;
  lede: ReactNode;
  footer: ReactNode;
  onClose: () => void;
}) {
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  // The post opens in full; "see less" folds it like LinkedIn does (remembered for this one only).
  const [foldedFor, setFoldedFor] = useState<string | null>(null);
  const [lightboxSrc, setLightboxSrc] = useState<string | null>(null);

  const postId = shown?.postId ?? null;
  const versionNumber = shown?.versionNumber ?? null;
  const platform = shown?.platform ?? null;
  const key = shown ? `${shown.key}:${attempt}` : "";

  // The browser's copy shows at once; the effect below always asks the server, and its answer (or error) replaces it.
  const [openedFor, setOpenedFor] = useState("");
  if (opened && postId !== null && openedFor !== key) {
    setOpenedFor(key);
    const copy = peekVersion(postId, versionNumber, platform, key);
    if (copy) setLoaded(copy);
  }

  useEffect(() => {
    if (!opened || postId === null) return;
    let cancelled = false;
    loadVersion(postId, versionNumber, platform, key).then((result) => {
      if (!cancelled) setLoaded(result);
    });
    return () => {
      cancelled = true;
    };
  }, [opened, postId, versionNumber, platform, key]);

  const result = loaded && loaded.key === key ? loaded : null;
  const version = result?.version ?? null;
  const expanded = !shown || foldedFor !== shown.key;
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
      <Notice
        tone="warning"
        title={versionNumber === null ? "This post has no versions yet" : `Version ${versionNumber} is no longer on this post`}
      >
        Open the post to see the versions it has now.
      </Notice>
    );
  } else {
    body = (
      <VersionPreview
        version={version}
        foldChars={result.foldChars}
        expanded={expanded}
        onToggleExpand={() => setFoldedFor(expanded ? (shown?.key ?? null) : null)}
        onImageClick={imageSrc ? () => setLightboxSrc(imageSrc) : undefined}
      />
    );
  }

  return (
    <>
      <Modal
        opened={opened}
        onClose={onClose}
        title={title}
        size={600}
        centered
        // Esc closes the image viewer on top first, not both at once.
        closeOnEscape={!lightboxSrc}
        closeButtonProps={{ "aria-label": "Close the preview" }}
      >
        {shown && (
          <>
            <p className="ui-dialog-lede">{lede}</p>
            <div className="ui-review-preview" aria-busy={!result || result.copy}>
              {body}
            </div>
            <div className="ui-dialog-footer" data-sticky>
              {footer}
            </div>
          </>
        )}
      </Modal>
      <ImageLightbox src={lightboxSrc} onClose={() => setLightboxSrc(null)} />
    </>
  );
}
