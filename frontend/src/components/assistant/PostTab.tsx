import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Button, SegmentedControl, Select } from "@mantine/core";
import {
  IconArrowRight,
  IconBrandLinkedin,
  IconCalendarEvent,
  IconExternalLink,
  IconFileText,
  IconLinkOff,
  IconRefresh,
} from "@tabler/icons-react";
import * as api from "../../api";
import type { LiveDraft } from "../../lib/agentStream";
import { formatDateTime } from "../../lib/format";
import ImageLightbox from "../ImageLightbox";
import { splitCaptionAndLink, type JustChanged, type LiveRewrite } from "../LinkedInPostPreview";
import { VersionPreview, VersionPreviewSkeleton } from "../VersionPreview";
import { EmptyPanel } from "../ui/EmptyPanel";
import { IconButton } from "../ui/IconButton";
import { Notice } from "../ui/Notice";
import { StatusChip } from "../ui/StatusChip";
import { clock, useNow } from "./clock";
import type { FocusPost } from "./focus";
import { captionParagraphs, type ParagraphQuote } from "./quote";
import { useTyped } from "./typing";
import type { PostRequests } from "./usePostRequests";

const PLATFORM = "LinkedIn";
const FALLBACK_FOLD_CHARS = 200;
// Up to this many versions the switcher is a row of buttons; more go in a list.
const VERSION_BUTTONS = 6;

// The `key` of a post shown from the browser's copy: the server has not answered yet.
const FROM_COPY = "copy";

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** An edit the Assistant is writing, or has just written (`finished`) and the post is not read again yet. */
export type PostTabDraft = LiveDraft & { finished: boolean };

/** The Assistant's latest change to a post (a post card's before and after); `key` tells one change from the next. */
export interface PostTabChange {
  key: string;
  postId: number;
  version: number | null;
  parts: api.AssistantChangePart[];
}

/** The image of a version the Assistant is making, or has just made (`finished`) and the post is not read again yet. */
export interface PostTabImage {
  postId: number;
  version: number;
  since: number;
  /** The step it is at. */
  step: string | null;
  finished: boolean;
}

/** Which paragraphs of the caption now (from 0) are the ones a change put in. Each is checked against the text, so a
 * post not read again yet marks nothing. */
function changedParagraphs(parts: api.AssistantChangePart[], paragraphs: string[]): number[] {
  const marked: number[] = [];
  let at = 0;
  for (const part of parts) {
    if (part.kind === "same") at += part.count;
    else if (part.kind === "added") {
      if (paragraphs[at] === part.text.trim()) marked.push(at);
      at += 1;
    }
  }
  return marked;
}

// The Post tab of the work panel: the post the chat is working on, as it looks on LinkedIn, with its versions. It
// follows the version the Assistant made or changed last; picking another one stays until the Assistant changes the
// post again. While the Assistant is making a new post, the tab shows it being made. The whole caption shows, and
// pointing at a paragraph offers "Ask about this": it goes in the message box, and the Assistant changes only it.
// While the Assistant edits the post, the tab shows the new words in place as they are written, and once the post is
// read again it marks the paragraphs that changed for a few seconds. "Generate image" under the image's placeholder
// asks the Assistant for the version's image: its progress shows in the image's place, and then the image. Once the
// Director approved the post, Post on LinkedIn and Schedule ask the Assistant too, and Remove from LinkedIn once it is
// posted; it shows a "Go ahead?" card first.
export function PostTab({
  posts,
  postId,
  versionNumber,
  reloadKey,
  makingSince,
  onSelectPost,
  onTopic,
  onShown,
  onAskAbout,
  draft = null,
  change = null,
  image = null,
  onMakeImage,
  makeImageDisabled = false,
  requests,
}: {
  /** Posts this chat touched, the latest last. */
  posts: FocusPost[];
  postId: number | null;
  /** The version to show: the one made or changed last; null for the newest. */
  versionNumber: number | null;
  /** Changes whenever the Assistant changes a post, to read it again. */
  reloadKey: string;
  /** When the Assistant started making a new post, while it does. */
  makingSince: number | null;
  onSelectPost: (postId: number) => void;
  /** Says which topic the post shown is made from, once it is read. */
  onTopic?: (postId: number, topicId: number | null) => void;
  /** Says which version is shown, and whether it has an image (for the message box's commands). */
  onShown?: (postId: number, version: number, hasImage: boolean) => void;
  /** The person pointed at a paragraph: the next message is about it. */
  onAskAbout?: (quote: ParagraphQuote) => void;
  /** The edit being written (its words show in place), or just written. */
  draft?: PostTabDraft | null;
  /** The Assistant's latest change: its paragraphs are marked once the post is read again. */
  change?: PostTabChange | null;
  /** The version's image being made, or just made. */
  image?: PostTabImage | null;
  /** The person asks for the image of the version shown. */
  onMakeImage?: (postId: number, version: number) => void;
  /** It can't be asked for now (a reply is being written, or the chat waits for the person). */
  makeImageDisabled?: boolean;
  /** Posting, scheduling and removing the post, once it is approved or posted. */
  requests: PostRequests;
}) {
  // The post as last read, and for which reloadKey: until a change is read again, the words written stay shown.
  const [detail, setDetail] = useState<{ post: api.ContentPostDetail; key: string } | null>(null);
  const [openedFor, setOpenedFor] = useState<number | null>(null);
  if (openedFor !== postId) {
    setOpenedFor(postId);
    const copy = postId === null || detail?.post.id === postId ? null : api.peekContentPost(postId);
    if (copy) setDetail({ post: copy.data, key: FROM_COPY });
  }
  const [error, setError] = useState<{ postId: number; text: string; gone: boolean } | null>(null);
  const [reloads, setReloads] = useState(0);
  const [picked, setPicked] = useState<{ key: string; version: number } | null>(null);
  const [expanded, setExpanded] = useState(true);
  const [lightbox, setLightbox] = useState<string | null>(null);
  const [foldChars, setFoldChars] = useState(FALLBACK_FOLD_CHARS);
  const now = useNow(makingSince !== null || Boolean(image && !image.finished));

  useEffect(() => {
    api
      .getContentConfig()
      .then((cfg) => setFoldChars(cfg.fold_desktop_chars))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (postId === null) return;
    let current = true;
    const key = `${postId}|${reloadKey}`;
    api
      .getContentPost(postId)
      .then((post) => {
        if (!current) return;
        setDetail({ post, key });
        setError(null);
        onTopic?.(post.id, post.topic_id);
      })
      .catch((e) => {
        if (!current) return;
        const gone = e instanceof api.ApiError && e.status === 404;
        // A deleted post, or a copy the server didn't confirm, is not left on screen.
        setDetail((d) => (gone || d?.key === FROM_COPY ? null : d));
        setError({ postId, text: errorText(e), gone });
      });
    return () => {
      current = false;
    };
  }, [postId, reloadKey, reloads, onTopic]);

  const loaded = detail?.post.id === postId ? detail.post : null;
  const fresh = detail?.key === `${postId}|${reloadKey}`;
  const drafting = draft && draft.postId === postId && (!draft.finished || !fresh) ? draft : null;
  const imaging = image && image.postId === postId && (!image.finished || !fresh) ? image : null;
  const pf = loaded ? (loaded.platforms.find((p) => p.platform === PLATFORM) ?? loaded.platforms[0]) : undefined;
  const versions = [...(pf?.versions ?? [])].sort((a, b) => a.version_number - b.version_number);
  const pickKey = `${postId}|${reloadKey}`;
  const wanted = drafting ? drafting.versionNumber : picked?.key === pickKey ? picked.version : versionNumber;
  const version = versions.find((v) => v.version_number === wanted) ?? versions[versions.length - 1];
  const shownId = loaded?.id ?? null;
  const shownNumber = version?.version_number ?? null;
  const shownImage = Boolean(version?.image_url);

  useEffect(() => {
    if (shownId !== null && shownNumber !== null) onShown?.(shownId, shownNumber, shownImage);
  }, [shownId, shownNumber, shownImage, onShown]);
  // The words written so far, typed out as they come in bursts (the chat's box under the edit types them alike).
  const typed = useTyped(drafting?.text ?? "");

  if (makingSince !== null) {
    return (
      <div className="ui-wp-post" aria-busy="true">
        <p className="ui-wp-making" role="status">
          Making the post… <span className="ui-wp-clock">{clock(now - makingSince)}</span>
        </p>
        <p className="ui-wp-hint">It takes 1–3 minutes. It shows here as soon as it is ready.</p>
        <VersionPreviewSkeleton />
      </div>
    );
  }

  if (postId === null) {
    return (
      <EmptyPanel
        compact
        icon={IconFileText}
        title="No post in this chat yet"
        description="Ask the Assistant to make a post from a topic, or to open one of your posts. It shows here, and changes as the Assistant works on it."
      />
    );
  }

  if (!loaded) {
    if (error?.postId === postId && error.gone) {
      return (
        <EmptyPanel
          compact
          icon={IconFileText}
          title={`Post ${postId} was deleted`}
          description="It is no longer on the Content page. Ask the Assistant to make a new post, or to open another one."
        />
      );
    }
    if (error?.postId === postId) {
      return (
        <Notice
          tone="error"
          action={
            <Button size="compact-sm" variant="default" onClick={() => setReloads((n) => n + 1)}>
              Retry
            </Button>
          }
        >
          Couldn't load post {postId}. {error.text}
        </Notice>
      );
    }
    return (
      <div className="ui-wp-post" aria-busy="true">
        <VersionPreviewSkeleton />
      </div>
    );
  }

  const scheduled = pf?.status === "Scheduled";
  const postable = scheduled || pf?.status === "Ready to post";
  // Posting, scheduling and removing wait for the server's answer: a copy may say where the post was before.
  const linkedinDisabled = requests.disabled || detail?.key === FROM_COPY;
  const pick = (n: number) => setPicked({ key: pickKey, version: n });
  const saving = Boolean(drafting && (drafting.done || drafting.finished) && typed === drafting.text);
  const live: LiveRewrite | null =
    drafting && version?.version_number === drafting.versionNumber
      ? {
          paragraph: drafting.paragraph,
          text: typed,
          saving,
          label: saving
            ? "Saving…"
            : drafting.fixing
              ? `Fixing: ${drafting.fixing}…`
              : drafting.paragraph !== null
                ? `Writing paragraph ${drafting.paragraph}…`
                : "Rewriting the caption…",
        }
      : null;
  const changed: JustChanged | null =
    !drafting && fresh && change && version && change.postId === loaded.id && change.version === version.version_number
      ? {
          key: change.key,
          paragraphs: changedParagraphs(change.parts, captionParagraphs(splitCaptionAndLink(version.caption).body)),
        }
      : null;

  return (
    <div className="ui-wp-post">
      {posts.length > 1 && (
        <Select
          className="ui-wp-switch"
          aria-label="Post shown"
          size="sm"
          allowDeselect={false}
          value={String(postId)}
          data={[...posts].reverse().map((p) => ({
            value: String(p.postId),
            label: `Post ${p.postId}${p.postId === loaded.id ? ` · ${loaded.topic_name ?? ""}` : p.title ? ` · ${p.title}` : ""}`,
          }))}
          onChange={(v) => v && onSelectPost(Number(v))}
        />
      )}

      <header className="ui-wp-head">
        <div className="ui-wp-head-text">
          <span className="ui-wp-eyebrow">
            Post {loaded.id} · {pf?.platform ?? PLATFORM}
          </span>
          <h3 className="ui-wp-title">{loaded.topic_name ?? `Post ${loaded.id}`}</h3>
        </div>
        <IconButton label="Read the post again" onClick={() => setReloads((n) => n + 1)}>
          <IconRefresh size={16} stroke={1.75} aria-hidden="true" />
        </IconButton>
      </header>

      {!version ? (
        <p className="ui-wp-hint">This post has no versions yet.</p>
      ) : (
        <>
          <div className="ui-wp-versions">
            {versions.length > 1 &&
              (versions.length <= VERSION_BUTTONS ? (
                <SegmentedControl
                  size="sm"
                  aria-label="Version"
                  value={String(version.version_number)}
                  onChange={(v) => pick(Number(v))}
                  data={versions.map((v) => ({ value: String(v.version_number), label: `V${v.version_number}` }))}
                />
              ) : (
                <Select
                  size="sm"
                  aria-label="Version"
                  allowDeselect={false}
                  value={String(version.version_number)}
                  onChange={(v) => v && pick(Number(v))}
                  data={versions.map((v) => ({ value: String(v.version_number), label: `Version ${v.version_number}` }))}
                />
              ))}
            <span className="ui-wp-version-name">
              {versions.length === 1 ? "Version 1" : `Version ${version.version_number} of ${versions.length}`}
            </span>
            <StatusChip kind="post" value={version.status} />
          </div>

          <VersionPreview
            version={version}
            foldChars={foldChars}
            expanded={expanded || Boolean(live) || Boolean(changed?.paragraphs.length)}
            onToggleExpand={() => setExpanded((x) => !x)}
            onImageClick={version.image_url ? () => setLightbox(api.imageUrl(version.image_url as string)) : undefined}
            live={live}
            changed={changed}
            onAskAbout={
              onAskAbout && !drafting
                ? (paragraph, text) =>
                    onAskAbout({ postId: loaded.id, version: version.version_number, paragraph, text })
                : undefined
            }
            imageMaking={
              imaging?.version === version.version_number ? { step: imaging.step, time: clock(now - imaging.since) } : null
            }
            // A version in review or approved keeps the image it has (or none).
            onMakeImage={
              onMakeImage && !version.pending_approval && !version.is_approved
                ? () => onMakeImage(loaded.id, version.version_number)
                : undefined
            }
            makeImageDisabled={makeImageDisabled}
          />
        </>
      )}

      {scheduled && pf?.scheduled_for && (
        <p className="ui-wp-hint">
          Scheduled for {formatDateTime(pf.scheduled_for)}
          {pf.scheduled_by ? ` by ${pf.scheduled_by}` : ""}.
        </p>
      )}

      <div className="ui-wp-actions">
        {postable && (
          <Button
            disabled={linkedinDisabled}
            leftSection={<IconBrandLinkedin size={16} stroke={1.75} aria-hidden="true" />}
            onClick={() => requests.onPublish(loaded.id)}
          >
            Post on LinkedIn
          </Button>
        )}
        {postable && (
          <Button
            variant="default"
            disabled={linkedinDisabled}
            leftSection={<IconCalendarEvent size={16} stroke={1.75} aria-hidden="true" />}
            onClick={() => requests.onSchedule(loaded.id, loaded.topic_name ?? `Post ${loaded.id}`)}
          >
            {scheduled ? "Change time" : "Schedule"}
          </Button>
        )}
        {pf?.post_url && (
          <Button
            component="a"
            href={pf.post_url}
            target="_blank"
            rel="noreferrer"
            variant="default"
            rightSection={<IconExternalLink size={16} stroke={1.75} aria-hidden="true" />}
          >
            View on LinkedIn
          </Button>
        )}
        {pf?.status === "Posted" && requests.onRemove && (
          <Button
            variant="danger"
            disabled={linkedinDisabled}
            leftSection={<IconLinkOff size={16} stroke={1.75} aria-hidden="true" />}
            onClick={() => requests.onRemove?.(loaded.id)}
          >
            Remove from LinkedIn
          </Button>
        )}
        <Button
          component={Link}
          to={`/content/posts/${loaded.id}`}
          variant="default"
          rightSection={<IconArrowRight size={16} stroke={1.75} aria-hidden="true" />}
        >
          Open in Content
        </Button>
      </div>

      <ImageLightbox src={lightbox} onClose={() => setLightbox(null)} />
    </div>
  );
}
