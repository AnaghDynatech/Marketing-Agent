import { Tooltip } from "@mantine/core";
import { IconBan } from "@tabler/icons-react";
import * as api from "../api";
import LinkedInPostPreview, {
  hookFits,
  splitCaptionAndLink,
  type ImageMaking,
  type JustChanged,
  type LiveRewrite,
} from "./LinkedInPostPreview";
import { hookStatusValue } from "../lib/status";
import { StatusChip } from "./ui/StatusChip";
import { Notice } from "./ui/Notice";
import { Disclosure } from "./ui/Disclosure";
import { Chip } from "./ui/Chip";
import { VersionSources } from "./VersionSources";

// What one version says and shows, read-only: its warnings, the LinkedIn preview, the hook check, the image brief,
// what the image should contain, where each line comes from and the version's angle. One definition for the post page's version cards and the
// Approvals preview, so a reviewer sees exactly what the creator saw.

const LAYOUT_LABELS: Record<string, string> = {
  headline_boxes: "Headline + 3 boxes",
  carousel: "Carousel",
  one_pager: "One-pager",
  event_or_webinar: "Event / webinar",
};

type GraphicLine = { label: string; text: string };

// Every line of the text on the image with where it goes (Marketing's guidelines: "label every line, so the designer
// doesn't have to guess"). A one-pager uses the guidelines' names: Title, Subtitle, Introduction, Section 1 items
// (each with an icon), Section 2 items (each with a bold label) and Footer.
function graphicLines(g: api.Graphic, layout: string | null): GraphicLine[] {
  const onePager = layout === "one_pager";
  const lines: GraphicLine[] = [];
  const add = (label: string, text: string | undefined) => {
    if (text && text.trim()) lines.push({ label, text: text.trim() });
  };
  add(onePager ? "Title" : "Headline", g.headline);
  add(onePager ? "Subtitle" : "Subheadline", g.subheadline);
  add("Introduction", g.intro);
  (g.boxes ?? []).forEach((b, i) => add(`Box ${i + 1}`, b.detail ? `${b.title}: ${b.detail}` : b.title));
  add("Bottom line", g.bottom_line);
  (g.slides ?? []).forEach((s, i) => {
    add(`Slide ${i + 1} title`, s.title);
    add(`Slide ${i + 1} body`, s.body);
  });
  const shownAs = onePager && g.intro ? [" (icon)", " (bold label)"] : [];
  (g.sections ?? []).forEach((sec, i) => {
    add(`Section ${i + 1} heading`, sec.title);
    add(`Section ${i + 1} text`, sec.body);
    (sec.bullets ?? []).forEach((item, j) => {
      // Section 1's icon: the Content agent's pick, when it made one (the image picks one from the words otherwise).
      const icon = i === 0 && shownAs.length ? sec.icons?.[j] : undefined;
      add(`Section ${i + 1}, item ${j + 1}${icon ? ` (icon: ${icon})` : (shownAs[i] ?? "")}`, item);
    });
  });
  (g.details ?? []).forEach((d, i) => add(`Detail ${i + 1}`, d));
  add(onePager ? "Footer" : "Call to action", g.cta_line);
  add(onePager ? "Footer website" : "Contact line", g.contact);
  return lines;
}

// What the generated image should contain: layout, the text on it, and the
// visual direction. Collapsed by default.
function ImageContent({
  layout,
  angle,
  graphic,
  visualDirection,
}: {
  layout: string | null;
  /** The content angle the page was written in (a notebook note), shown beside the layout. */
  angle?: string | null;
  graphic: api.Graphic;
  visualDirection: api.VisualDirection;
}) {
  const lines = graphicLines(graphic, layout);
  const hasVisualDirection =
    visualDirection && (visualDirection.primary_visual || visualDirection.eye_catcher_needed || visualDirection.avoid?.length);
  if (!layout && lines.length === 0 && !hasVisualDirection) return null;

  return (
    <Disclosure
      title="Image content"
      meta={
        layout || angle ? (
          <>
            {layout && <Chip>{LAYOUT_LABELS[layout] ?? layout}</Chip>}
            {angle && (
              <Tooltip label="The content angle this page was written in, from the notebook">
                <span>
                  <Chip label={`Content angle: ${angle}`}>{angle}</Chip>
                </span>
              </Tooltip>
            )}
          </>
        ) : undefined
      }
    >
      {lines.length > 0 && (
        <div>
          <h4>Text on the image</h4>
          <ul>
            {lines.map((line, i) => (
              <li key={i}>
                <strong>{line.label}:</strong> {line.text}
              </li>
            ))}
          </ul>
        </div>
      )}
      {hasVisualDirection && (
        <div>
          <h4>What the image should show</h4>
          {visualDirection.eye_catcher_needed && visualDirection.eye_catcher_text && (
            <p>
              Eye-catcher: <strong>{visualDirection.eye_catcher_text}</strong>
            </p>
          )}
          {visualDirection.primary_visual && <p>Picture: {visualDirection.primary_visual}</p>}
          {visualDirection.avoid?.length > 0 && (
            <p>
              <IconBan size={12} stroke={1.75} aria-hidden="true" /> Avoid: {visualDirection.avoid.join("; ")}
            </p>
          )}
        </div>
      )}
    </Disclosure>
  );
}

export function VersionPreview({
  version,
  foldChars,
  expanded,
  compareMode = false,
  onToggleExpand,
  onImageClick,
  onAskAbout,
  live,
  changed,
  imageMaking,
  onMakeImage,
  makeImageDisabled,
}: {
  version: api.ContentVersion;
  foldChars: number;
  expanded: boolean;
  compareMode?: boolean;
  onToggleExpand: () => void;
  onImageClick?: () => void;
  /** Pointing at a paragraph of the caption offers "Ask about this" (the Assistant's Post tab). */
  onAskAbout?: (paragraph: number, text: string) => void;
  /** The Assistant rewriting the caption: its words show in place as they come (the Assistant's Post tab). */
  live?: LiveRewrite | null;
  /** Paragraphs the Assistant has just changed, marked for a few seconds (the Assistant's Post tab). */
  changed?: JustChanged | null;
  /** The Assistant making this version's image: it shows in the image's place (the Assistant's Post tab). */
  imageMaking?: ImageMaking | null;
  /** Offers "Generate image" while the version has none (the Assistant's Post tab). */
  onMakeImage?: () => void;
  makeImageDisabled?: boolean;
}) {
  const { body, link } = splitCaptionAndLink(version.caption);
  const needsAttention =
    version.grounding_warning || version.validation_warnings.length > 0 || version.missing_info.length > 0;
  const fits = hookFits(body, foldChars);

  return (
    <>
      {needsAttention && (
        <Notice
          tone="warning"
          title="Needs a look"
          details={
            <ul className="ui-notice-list">
              {version.grounding_warning && (
                <li>
                  <strong>Unverified claim(s):</strong> these snippets weren't found in the source material:{" "}
                  {version.unsupported_snippets.join("; ")}
                </li>
              )}
              {version.validation_warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
              {version.missing_info.length > 0 && <li>Needs: {version.missing_info.join(" ")}</li>}
            </ul>
          }
        >
          {null}
        </Notice>
      )}

      <LinkedInPostPreview
        body={body}
        link={link}
        hashtags={version.hashtags}
        imageText={version.image_text}
        imageSrc={version.image_url ? api.imageUrl(version.image_url) : null}
        foldChars={foldChars}
        expanded={expanded}
        compareMode={compareMode}
        onToggleExpand={onToggleExpand}
        onImageClick={onImageClick}
        onAskAbout={onAskAbout}
        live={live}
        changed={changed}
        imageMaking={imageMaking}
        onMakeImage={onMakeImage}
        makeImageDisabled={makeImageDisabled}
      />

      <div className="ui-version-meta">
        <StatusChip kind="hook" value={hookStatusValue(fits)} />
        {version.image_brief && (
          <Tooltip label={version.image_brief} multiline w={300}>
            <p className="ui-version-brief" tabIndex={0}>
              <strong>Image brief:</strong> {version.image_brief}
            </p>
          </Tooltip>
        )}
      </div>

      <ImageContent
        layout={version.layout}
        angle={version.angle}
        graphic={version.graphic}
        visualDirection={version.visual_direction}
      />

      <VersionSources version={version} />

      {version.post_description && (
        <p className="ui-version-angle">
          <span className="ui-version-angle-label">About this version</span>
          {version.post_description}
        </p>
      )}
    </>
  );
}

// Same footprint as a VersionPreview while the post loads.
export function VersionPreviewSkeleton() {
  return (
    <>
      <div className="ui-li-post" aria-hidden="true">
        <div className="ui-li-author">
          <span className="ui-sk ui-avatar" />
          <span className="ui-sk ui-sk-text">Dynatech Consultancy · Company page</span>
        </div>
        <p className="ui-li-body">
          <span className="ui-sk ui-sk-text">
            A first paragraph of the post that runs a couple of lines long before the fold, about this much text.
          </span>
        </p>
        <span className="ui-sk ui-sk-block" />
      </div>
      <span className="ui-sk ui-sk-text" aria-hidden="true">
        Hook fits · Image brief
      </span>
    </>
  );
}
