import { Avatar } from "./ui/Avatar";
import { ImageFrame } from "./ui/ImageFrame";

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
}: Props) {
  const isTruncated = body.length > foldChars;
  const visibleText = expanded || !isTruncated ? body : body.slice(0, foldChars);

  return (
    <div className="ui-li-post">
      <div className="ui-li-author">
        <Avatar name={COMPANY_NAME} />
        <div>
          <div className="ui-li-author-name">{COMPANY_NAME}</div>
          <div className="ui-li-author-meta">Company page · Now</div>
        </div>
      </div>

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
        <ImageFrame src={imageSrc} alt={imageText || "Post image"} placeholderText={imageText} onOpen={onImageClick} />
        {imageSrc ? (
          onImageClick && (
            <button type="button" className="ui-li-media-link" onClick={onImageClick}>
              View full image
            </button>
          )
        ) : (
          <p className="ui-li-media-note">Placeholder only — no image generated yet</p>
        )}
      </div>
    </div>
  );
}
