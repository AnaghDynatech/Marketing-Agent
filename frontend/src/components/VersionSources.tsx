import { IconExternalLink, IconPencil, IconUser } from "@tabler/icons-react";
import type * as api from "../api";
import { formatDate } from "../lib/format";
import { Disclosure } from "./ui/Disclosure";
import { Chip } from "./ui/Chip";
import { StatusChip } from "./ui/StatusChip";
import { LineMarks, SourceNumber, type CitationMark } from "./ui/CitedText";

// Where each line of a post version is taken from (content_agent/citations.py): the caption sentence by sentence and
// every line of the text on the image, each followed by the number of the source it comes from (hover or focus it
// for the exact words), then the numbered sources. Collapsed by default; its header says how many lines could not be
// confirmed. Versions made before 15 Dec 2026 have no citations and say so.

function marksFor(c: api.VersionCitation, sources: api.VersionSource[]): CitationMark[] {
  const quotesBySource = new Map<number, string[]>();
  for (const s of c.support) quotesBySource.set(s.source, [...(quotesBySource.get(s.source) ?? []), s.quote]);
  return [...quotesBySource].flatMap(([n, quotes]) => {
    const source = sources[n - 1];
    return source ? [{ n, source, quotes }] : [];
  });
}

function Line({ citation, sources }: { citation: api.VersionCitation; sources: api.VersionSource[] }) {
  // The marks stay on the line of the sentence's last word.
  const cut = citation.text.lastIndexOf(" ") + 1;
  return (
    <>
      {citation.text.slice(0, cut)}
      <span className="ui-cite-tail">
        {citation.text.slice(cut)}
        <LineMarks status={citation.status} marks={marksFor(citation, sources)} />
      </span>
    </>
  );
}

export function VersionSources({ version }: { version: api.ContentVersion }) {
  const sources = version.sources ?? [];
  const citations = version.citations ?? [];
  const caption = citations.filter((c) => c.part === "caption");
  const graphic = citations.filter((c) => c.part === "graphic");
  const unconfirmed = citations.filter((c) => c.status === "unconfirmed").length;
  const edited = citations.some((c) => c.status === "edited");

  const meta =
    citations.length > 0 ? (
      <span className="ui-version-sources-meta">
        {unconfirmed > 0 && (
          <StatusChip tone="warning" label={`${unconfirmed} not confirmed`} withIcon={false} />
        )}
        <Chip>
          {sources.length} {sources.length === 1 ? "source" : "sources"}
        </Chip>
      </span>
    ) : undefined;

  return (
    <Disclosure title="Sources" meta={meta}>
      {citations.length === 0 ? (
        <p>This version has no line-by-line sources: it was made before they were recorded, or edited by hand from such a version.</p>
      ) : (
        <>
          {caption.length > 0 && (
            <div>
              <h4>Caption</h4>
              <p className="ui-version-cited">
                {caption.map((c, i) => (
                  <span key={i}>
                    {i > 0 && " "}
                    <Line citation={c} sources={sources} />
                  </span>
                ))}
              </p>
            </div>
          )}
          {graphic.length > 0 && (
            <div>
              <h4>Text on the image</h4>
              <ul className="ui-version-cited-lines">
                {graphic.map((c, i) => (
                  <li key={i}>
                    <span className="ui-version-cited-label">{c.label}</span>
                    <span className="ui-version-cited">
                      <Line citation={c} sources={sources} />
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div>
            <h4>Sources</h4>
            <ul className="ui-version-sources">
              {sources.map((s, i) => (
                <li key={i}>
                  <SourceNumber n={i + 1} />
                  <span className="ui-version-source">
                    <span className="ui-version-source-name">
                      {s.source}
                      {s.is_primary && sources.length > 1 && <Chip>Main</Chip>}
                    </span>
                    {s.url ? (
                      <a className="ui-version-source-link" href={s.url} target="_blank" rel="noreferrer">
                        {s.title}
                        <IconExternalLink size={14} stroke={1.75} aria-hidden="true" />
                      </a>
                    ) : (
                      <span>{s.title}</span>
                    )}
                    {(s.published || !s.read) && (
                      <span className="ui-version-source-date">
                        {[s.published ? formatDate(s.published) : null, s.read ? null : "Page could not be read: only its title and the topic's quotes from it were used"]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          </div>
          <p className="ui-version-cite-note">
            The number after each line is the source it is taken from; hover over it to see the exact words.{" "}
            <IconPencil size={12} stroke={2} aria-hidden="true" /> marks the agent&apos;s own wording
            {edited && (
              <>
                {" "}
                and <IconUser size={12} stroke={2} aria-hidden="true" /> a line edited by hand
              </>
            )}
            ; ? means the words could not be found in the source.
          </p>
        </>
      )}
    </Disclosure>
  );
}
