import { useCallback } from "react";
import { Button, Loader } from "@mantine/core";
import { IconMessageCircle, IconPhoto } from "@tabler/icons-react";
import { Avatar } from "./ui/Avatar";
import { ImageFrame } from "./ui/ImageFrame";
import { captionParagraphs } from "./assistant/quote";

const LINK_LINE_RE = /^(https?:\/\/\S+)$/;

/** Shown as the author of every preview. */
export const COMPANY_NAME = "Dynatech Consultancy";

/** Captions written before 21 Dec 2026 end with the source link on its own
 * line (new ones carry no link: Marketing's guidelines). Splitting it out lets
 * the preview hide it until expanded, matching how LinkedIn itself only shows
 * the link/hashtags past the fold. */
export function splitCaptionAndLink(caption: string): { body: string; link: string | null } {
  const lines = caption.split("\n");
  const lastNonEmpty = [...lines].reverse().find((l) => l.trim() !== "");
  if (lastNonEmpty && LINK_LINE_RE.test(lastNonEmpty.trim())) {
    const idx = lines.lastIndexOf(lastNonEmpty);
    const body = lines.slice(0, idx).join("\n").replace(/\n+$/, "");
    return { body, link: lastNonEmpty.trim() };
  }
  return { body: caption, link: null };
}

const SENTENCE_SPLIT_RE = /(?<=[.!?])\s+/;

/** Compare mode doesn't diff text (these versions are meant to differ, not
 * drift apart accidentally) - it highlights the two spots that actually
 * carry the angle: the opening hook and the closing call to action. */
// Marks the first and last sentences in place, so the post keeps its own line breaks.
function renderWithHighlightedEnds(text: string) {
  const sentences = text.split(SENTENCE_SPLIT_RE).filter((s) => s.trim());
  if (sentences.length < 2) return text;
  const first = sentences[0].trim();
  const last = sentences[sentences.length - 1].trim();
  const firstStart = text.indexOf(first);
  const firstEnd = firstStart + first.length;
  const lastStart = text.lastIndexOf(last);
  if (firstStart < 0 || lastStart < firstEnd) return text;
  return (
    <>
      {text.slice(0, firstStart)}
      <mark className="ui-li-hook">{first}</mark>
      {text.slice(firstEnd, lastStart)}
      <mark className="ui-li-cta">{last}</mark>
      {text.slice(lastStart + last.length)}
    </>
  );
}

/** Mirrors the backend's check_hook_fold: does the opening sentence end
 * within `foldChars`? Computed client-side so the desktop/mobile toggle
 * updates the indicator live, without a round trip. */
export function hookFits(body: string, foldChars: number): boolean {
  const match = body.match(/^.*?[.!?](?=\s|$)/);
  if (!match) return false;
  return match[0].length <= foldChars;
}

/** The Assistant rewriting the caption, shown in place while it writes (the Assistant's Post tab). */
export interface LiveRewrite {
  /** The paragraph being rewritten (1 = the first line), or null when the whole caption is. */
  paragraph: number | null;
  /** The words so far (empty until the first ones come: the old text shows faded meanwhile). */
  text: string;
  /** All written: being checked and saved. */
  saving: boolean;
  /** What the label on it says ("Writing paragraph 2…", "Saving…"). */
  label: string;
}

/** Paragraphs (counted from 0) the Assistant has just changed, marked for a few seconds; a new key marks them again. */
export interface JustChanged {
  key: string;
  paragraphs: number[];
}

type Shown = { text: string; state?: "writing" | "waiting"; changed?: boolean };

/** The caption's paragraphs as shown: with the words being written in place of the one rewritten. */
function shownParagraphs(body: string, live: LiveRewrite | null, changed: JustChanged | null): Shown[] {
  const paragraphs = captionParagraphs(body);
  if (live && live.paragraph !== null) {
    const at = live.paragraph - 1;
    const shown: Shown[] = paragraphs.map((text, i) =>
      i === at ? { text: live.text || text, state: live.text ? "writing" : "waiting" } : { text },
    );
    if (at >= paragraphs.length) shown.push({ text: live.text, state: "writing" });
    return shown;
  }
  if (live) {
    if (!live.text) return paragraphs.map((text) => ({ text, state: "waiting" }));
    return captionParagraphs(live.text).map((text) => ({ text, state: "writing" }));
  }
  return paragraphs.map((text, i) => ({ text, changed: Boolean(changed?.paragraphs.includes(i)) }));
}

/** The Assistant making this version's image, shown where the image goes. */
export interface ImageMaking {
  /** The step it is at ("Making the picture"). */
  step: string | null;
  /** How long it has taken ("0:32"). */
  time: string;
}

const reducedMotion = () =>
  typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

interface Props {
  body: string;
  link: string | null;
  hashtags: string[];
  imageText: string;
  imageSrc?: string | null;
  foldChars: number;
  expanded: boolean;
  compareMode?: boolean;
  onToggleExpand: () => void;
  onImageClick?: () => void;
  /** Pointing at a paragraph shows its number and "Ask about this" (the whole caption must be shown). */
  onAskAbout?: (paragraph: number, text: string) => void;
  /** The Assistant rewriting the caption: its words show in place as they come. */
  live?: LiveRewrite | null;
  /** Paragraphs the Assistant has just changed, marked for a few seconds. */
  changed?: JustChanged | null;
  /** The image is being made: it shows its progress in the image's place. */
  imageMaking?: ImageMaking | null;
  /** Offers "Generate image" under the placeholder, while there is no image. */
  onMakeImage?: () => void;
  /** The offer shows but can't be used now (a reply is being written). */
  makeImageDisabled?: boolean;
}

// A LinkedIn-style post: author row, text folded at `foldChars` with "…see more",
// link + hashtags once expanded, then the image (whole, never cropped) or a placeholder.
export default function LinkedInPostPreview({
  body,
  link,
  hashtags,
  imageText,
  imageSrc,
  foldChars,
  expanded,
  compareMode = false,
  onToggleExpand,
  onImageClick,
  onAskAbout,
  live = null,
  changed = null,
  imageMaking = null,
  onMakeImage,
  makeImageDisabled = false,
}: Props) {
  const isTruncated = body.length > foldChars;
  const visibleText = expanded || !isTruncated ? body : body.slice(0, foldChars);
  const pointable = Boolean(onAskAbout) && (expanded || !isTruncated) && !compareMode;
  // The paragraph being rewritten comes into view when the words start (a stable callback: once per paragraph).
  const intoView = useCallback((el: HTMLDivElement | null) => {
    el?.scrollIntoView({ block: "nearest", behavior: reducedMotion() ? "auto" : "smooth" });
  }, []);
  const label = live && (
    <span className="ui-li-live-label" aria-hidden="true">
      <Loader size={10} color="var(--action-primary)" />
      {live.label}
    </span>
  );

  return (
    <div className="ui-li-post">
      <div className="ui-li-author">
        <Avatar name={COMPANY_NAME} />
        <div>
          <div className="ui-li-author-name">{COMPANY_NAME}</div>
          <div className="ui-li-author-meta">Company page · Now</div>
        </div>
      </div>

      {live ? (
        // The Assistant is rewriting it: the words come in place, with a caret, and nothing can be pointed at.
        <div className="ui-li-body" data-paragraphs data-live={live.paragraph === null ? "all" : "one"}>
          {live.paragraph === null && label}
          {shownParagraphs(body, live, null).map((p, i, all) => (
            <div
              key={p.state === "writing" && live.paragraph !== null ? `live-${i}` : i}
              ref={p.state && live.paragraph !== null ? intoView : undefined}
              className="ui-li-para"
              data-state={live.paragraph !== null ? p.state : p.state === "waiting" ? "waiting" : undefined}
            >
              <p className="ui-li-para-text">
                {p.text}
                {/* The caret: after the paragraph being written, or after the last one of a whole new caption. */}
                {p.state === "writing" && !live.saving && (live.paragraph !== null || i === all.length - 1) && (
                  <span className="ui-write-caret" aria-hidden="true" />
                )}
              </p>
              {live.paragraph !== null && p.state && label}
            </div>
          ))}
        </div>
      ) : pointable && onAskAbout ? (
        <div className="ui-li-body" data-paragraphs>
          {shownParagraphs(body, null, changed).map(({ text, changed: fresh }, i) => (
            // A tap (or a click) on a paragraph shows its tools too, for screens without a pointer to hover with.
            <div
              key={fresh ? `${changed?.key}:${i}` : i}
              className="ui-li-para"
              data-changed={fresh || undefined}
              tabIndex={-1}
              onClick={(e) => e.currentTarget.focus()}
            >
              {fresh && (
                <span className="ui-li-changed-label" aria-hidden="true">
                  Changed
                </span>
              )}
              <p className="ui-li-para-text">{text}</p>
              <div className="ui-li-para-tools">
                <span className="ui-li-para-number">Paragraph {i + 1}</span>
                <button
                  type="button"
                  className="ui-li-para-ask"
                  aria-label={`Ask the Assistant about paragraph ${i + 1}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onAskAbout(i + 1, text);
                  }}
                >
                  <IconMessageCircle size={14} stroke={2} aria-hidden="true" />
                  Ask about this
                </button>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <p className="ui-li-body">
          {expanded && compareMode ? renderWithHighlightedEnds(visibleText) : visibleText}
          {!expanded && isTruncated && (
            <span className="ui-li-fold">
              …
              <button type="button" className="ui-li-more" onClick={onToggleExpand} aria-expanded={false}>
                see more
              </button>
            </span>
          )}
        </p>
      )}

      {expanded && (
        <div className="ui-li-extra">
          {link && (
            <a className="ui-li-link" href={link} target="_blank" rel="noreferrer">
              {link}
            </a>
          )}
          {hashtags.length > 0 && (
            <p className="ui-li-tags">
              {hashtags.map((tag) => (
                <span key={tag}>{tag}</span>
              ))}
            </p>
          )}
          {isTruncated && (
            <button type="button" className="ui-li-more" data-less onClick={onToggleExpand} aria-expanded={true}>
              see less
            </button>
          )}
        </div>
      )}

      <div className="ui-li-media">
        {imageMaking ? (
          <div className="ui-image-frame" data-state="loading" data-making aria-busy="true">
            <div className="ui-image-making">
              <p className="ui-image-making-title">
                <Loader size={14} color="var(--action-primary)" aria-hidden="true" />
                <span role="status">Making the image…</span>
                <span className="ui-image-making-time">{imageMaking.time}</span>
              </p>
              {imageMaking.step && <p className="ui-image-making-step">{imageMaking.step}</p>}
            </div>
          </div>
        ) : (
          <ImageFrame src={imageSrc} alt={imageText || "Post image"} placeholderText={imageText} onOpen={onImageClick} />
        )}
        {imageMaking ? (
          <p className="ui-li-media-note">It shows here as soon as it is ready, in about a minute</p>
        ) : imageSrc ? (
          onImageClick && (
            <button type="button" className="ui-li-media-link" onClick={onImageClick}>
              View full image
            </button>
          )
        ) : (
          <div className="ui-li-media-row">
            <p className="ui-li-media-note">Placeholder only — no image generated yet</p>
            {onMakeImage && (
              <Button
                size="compact-sm"
                variant="default"
                leftSection={<IconPhoto size={14} stroke={1.75} aria-hidden="true" />}
                disabled={makeImageDisabled}
                onClick={onMakeImage}
              >
                Generate image
              </Button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
