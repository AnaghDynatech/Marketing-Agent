import { Tooltip } from "@mantine/core";
import { IconPencil, IconUser } from "@tabler/icons-react";
import type { ReactElement, ReactNode } from "react";
import type { TopicCitation } from "../../api";

type CitedSource = { source: string; title: string; url: string };

/** One source number after a line: which source (as numbered in its list) and every quote taken from it. */
export type CitationMark = { n: number; source: { source: string; title: string; url: string | null }; quotes: string[] };

const OWN_WORDS_HINT = "The agent's own wording: this sentence introduces the topic and takes no fact from a source.";
const UNCONFIRMED_HINT =
  "Source not confirmed: the words the agent named for this sentence were not found in its sources.";
const EDITED_HINT = "Written or changed by hand, so it is not linked to a source.";
const TOOLTIP_EVENTS = { hover: true, focus: true, touch: true };

const squash = (text: string) => text.replace(/\s+/g, " ").trim();

// A researched topic's caption or short brief with, after each sentence, where it is taken from: the number of each
// source (as numbered in the topic's source list; hover or focus it for the exact words taken, click it to open the
// article), a pencil for the agent's own wording, or "?" when the source could not be confirmed. Shows the plain text
// when the topic has no citations (made before they were recorded, or added by hand) or they don't match the text.
// `compact` (topic cards, whose caption is cut to 3 lines): the marks are pointers to the numbered source list for the
// mouse only, so Tab never lands on a mark hidden by the cut; the Topics page shows the full, keyboard-ready version.
export function CitedText({
  text,
  part,
  citations,
  sources,
  compact = false,
}: {
  text: string;
  part: TopicCitation["part"];
  citations?: TopicCitation[] | null;
  sources?: CitedSource[] | null;
  compact?: boolean;
}) {
  const lines = (citations ?? []).filter((c) => c.part === part);
  if (lines.length === 0 || squash(lines.map((c) => c.sentence).join(" ")) !== squash(text)) return <>{text}</>;
  const list = sources ?? [];
  return (
    <>
      {lines.map((c, i) => {
        // The marks stay on the line of the sentence's last word.
        const cut = c.sentence.lastIndexOf(" ") + 1;
        return (
          <span key={i}>
            {i > 0 && " "}
            {c.sentence.slice(0, cut)}
            <span className="ui-cite-tail">
              {c.sentence.slice(cut)}
              <CitationMarks citation={c} sources={list} compact={compact} />
            </span>
          </span>
        );
      })}
    </>
  );
}

function Mark({ hint, wide, children }: { hint: ReactNode; wide?: boolean; children: ReactElement }) {
  return (
    <Tooltip label={hint} multiline w={wide ? 300 : 280} withinPortal events={TOOLTIP_EVENTS}>
      {children}
    </Tooltip>
  );
}

// A researched topic's sentence: its sources are named by link.
function CitationMarks({
  citation,
  sources,
  compact,
}: {
  citation: TopicCitation;
  sources: CitedSource[];
  compact: boolean;
}) {
  // One number per source; every quote taken from it goes in its tooltip.
  const quotesBySource = new Map<string, string[]>();
  if (citation.status === "sourced") {
    for (const s of citation.support) quotesBySource.set(s.url, [...(quotesBySource.get(s.url) ?? []), s.quote]);
  }
  const marks = [...quotesBySource].flatMap(([url, quotes]) => {
    const index = sources.findIndex((s) => s.url === url);
    return index < 0 ? [] : [{ n: index + 1, source: sources[index], quotes }];
  });
  return <LineMarks status={citation.status} marks={marks} compact={compact} />;
}

/**
 * The marks after one cited line: the number of each source it is taken from (hover or focus it for the exact words,
 * click it to open the page), a pencil for the agent's own wording, a person for a line edited by hand, or "?" when
 * the source could not be confirmed. `compact`: mouse-only pointers (topic cards, whose text is cut).
 */
export function LineMarks({
  status,
  marks,
  compact = false,
}: {
  status: "sourced" | "own_words" | "unconfirmed" | "edited";
  marks: CitationMark[];
  compact?: boolean;
}) {
  // A focusable mark with its own name for the keyboard and screen readers; on a compact card, mouse-only.
  const reach = (label: string) => (compact ? { "aria-hidden": true } : { tabIndex: 0, "aria-label": label });

  if (status === "own_words") {
    return (
      <Mark hint={OWN_WORDS_HINT}>
        <span className="ui-cite" data-tone="own" {...reach("The agent's own wording")}>
          <IconPencil size={12} stroke={2} aria-hidden="true" />
        </span>
      </Mark>
    );
  }
  if (status === "edited") {
    return (
      <Mark hint={EDITED_HINT}>
        <span className="ui-cite" data-tone="own" {...reach("Edited by hand")}>
          <IconUser size={12} stroke={2} aria-hidden="true" />
        </span>
      </Mark>
    );
  }
  if (status !== "sourced" || marks.length === 0) {
    return (
      <Mark hint={UNCONFIRMED_HINT}>
        <span className="ui-cite" data-tone="unconfirmed" {...reach("Source not confirmed")}>
          ?
        </span>
      </Mark>
    );
  }
  return (
    <>
      {marks.map(({ n, source, quotes }) => {
        const hint = (
          <span className="ui-cite-tip">
            <span className="ui-cite-tip-source">
              Source {n} · {source.source}
            </span>
            {quotes.map((q) => (
              <span key={q} className="ui-cite-tip-quote">
                “{q}”
              </span>
            ))}
          </span>
        );
        const label = `Source ${n}: ${source.title}. Words taken: ${quotes.join("; ")}`;
        return (
          <Mark key={n} hint={hint} wide>
            {compact ? (
              <span className="ui-cite" data-tone="source" aria-hidden="true">
                {n}
              </span>
            ) : source.url ? (
              <a className="ui-cite" data-tone="source" href={source.url} target="_blank" rel="noreferrer" aria-label={label}>
                {n}
              </a>
            ) : (
              <span className="ui-cite" data-tone="source" tabIndex={0} aria-label={label}>
                {n}
              </span>
            )}
          </Mark>
        );
      })}
    </>
  );
}

/** The number of a source in a topic's source list, matching the numbers after the sentences. */
export function SourceNumber({ n }: { n: number }) {
  return (
    <span className="ui-cite" data-tone="index">
      {n}
    </span>
  );
}
