import { Tooltip } from "@mantine/core";
import { IconBan } from "@tabler/icons-react";
import * as api from "../api";
import LinkedInPostPreview, { hookFits, splitCaptionAndLink } from "./LinkedInPostPreview";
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

function graphicText(g: api.Graphic): string[] {
  const lines: string[] = [];
  if (g.headline) lines.push(g.headline);
  if (g.subheadline) lines.push(g.subheadline);
  for (const b of g.boxes ?? []) lines.push(b.detail ? `${b.title}: ${b.detail}` : b.title);
  if (g.bottom_line) lines.push(g.bottom_line);
  (g.slides ?? []).forEach((s, i) => lines.push(`${i + 1}. ${s.title} - ${s.body}`));
  for (const sec of g.sections ?? []) {
    lines.push(sec.title);
    if (sec.body) lines.push(sec.body);
    for (const bullet of sec.bullets ?? []) lines.push(`- ${bullet}`);
  }
  for (const d of g.details ?? []) lines.push(d);
  if (g.cta_line) lines.push(g.cta_line);
  if (g.contact) lines.push(g.contact);
  return lines;
}

// What the generated image should contain: layout, the text on it, and the
// visual direction. Collapsed by default.
function ImageContent({
  layout,
  graphic,
  visualDirection,
}: {
  layout: string | null;
  graphic: api.Graphic;
  visualDirection: api.VisualDirection;
}) {
  const lines = graphicText(graphic);
  const hasVisualDirection =
    visualDirection && (visualDirection.primary_visual || visualDirection.eye_catcher_needed || visualDirection.avoid?.length);
  if (!layout && lines.length === 0 && !hasVisualDirection) return null;

  return (
    <Disclosure title="Image content" meta={layout ? <Chip>{LAYOUT_LABELS[layout] ?? layout}</Chip> : undefined}>
      {lines.length > 0 && (
        <div>
          <h4>Text on the image</h4>
          <ul>
            {lines.map((line, i) => (
              <li key={i}>{line}</li>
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
}: {
  version: api.ContentVersion;
  foldChars: number;
  expanded: boolean;
  compareMode?: boolean;
  onToggleExpand: () => void;
  onImageClick?: () => void;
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

      <ImageContent layout={version.layout} graphic={version.graphic} visualDirection={version.visual_direction} />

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
