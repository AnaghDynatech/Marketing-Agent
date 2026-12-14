import { Tooltip } from "@mantine/core";
import { Chip } from "./Chip";
import { StatusChip } from "./StatusChip";
import { ScoreMeter } from "./ScoreMeter";
import { ExternalLink } from "./ExternalLink";
import { CitedText, SourceNumber } from "./CitedText";
import type { TopicCitation } from "../../api";
import { sourceTypeInfo } from "../../lib/sourceType";

// One researched topic: rank, source kind, score, title (2 lines), caption (3 lines),
// "Open source" link and a date label in the footer. A researched topic can also show its pillar, a
// "Needs review" chip (reason on hover) and the articles it is built from, numbered; each sentence of the caption
// then shows which of them it is taken from (citations).
export function TopicCard({
  rank,
  sourceType,
  score,
  title,
  caption,
  link,
  dateLabel,
  pillar,
  reviewReason,
  sources,
  citations,
}: {
  rank: number | null;
  sourceType: string;
  score: number;
  title: string;
  caption: string;
  link?: string | null;
  dateLabel?: string;
  pillar?: string | null;
  /** Set when the topic is borderline and needs a person's review. */
  reviewReason?: string | null;
  sources?: { source: string; title: string; url: string; is_primary: boolean }[];
  /** Which sentence of the caption is taken from which source. */
  citations?: TopicCitation[];
}) {
  const source = sourceTypeInfo(sourceType);
  const SourceIcon = source.icon;
  return (
    <article className="ui-topic-card">
      <div className="ui-topic-card-top">
        {rank !== null && (
          <Chip tone="rank" label={`Rank ${rank}`}>
            #{rank}
          </Chip>
        )}
        <Chip icon={<SourceIcon size={14} stroke={1.75} aria-hidden="true" />}>{source.label}</Chip>
        <ScoreMeter score={score} />
      </div>
      {(pillar || reviewReason) && (
        <div className="ui-topic-card-flags">
          {pillar && <Chip>{pillar}</Chip>}
          {reviewReason && (
            <Tooltip label={reviewReason} multiline w={300} withinPortal>
              <span tabIndex={0} className="ui-topic-card-flag">
                <StatusChip tone="warning" label="Needs review" withIcon={false} />
              </span>
            </Tooltip>
          )}
        </div>
      )}
      <h3 className="ui-topic-card-title" title={title}>
        {title}
      </h3>
      <p className="ui-topic-card-caption">
        <CitedText text={caption} part="caption" citations={citations} sources={sources} compact />
      </p>
      {sources && sources.length > 0 && (
        <div className="ui-topic-card-sources">
          <span className="ui-topic-card-sources-label">
            Based on {sources.length} {sources.length === 1 ? "source" : "sources"}
          </span>
          <ul>
            {sources.map((s, i) => (
              <li key={s.url}>
                <SourceNumber n={i + 1} />
                {s.is_primary && <span className="ui-topic-card-main">Main: </span>}
                <a href={s.url} target="_blank" rel="noreferrer" title={s.title}>
                  {s.source}: {s.title}
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="ui-topic-card-footer">
        {link ? <ExternalLink href={link}>Open source</ExternalLink> : null}
        {dateLabel && <span className="ui-topic-card-date">{dateLabel}</span>}
      </div>
    </article>
  );
}

// Same shape while loading: real structure, shimmered stand-in text.
export function TopicCardSkeleton() {
  return (
    <div className="ui-topic-card" aria-hidden="true">
      <div className="ui-topic-card-top">
        <span className="ui-sk ui-chip">#10</span>
        <span className="ui-sk ui-chip">News feed</span>
        <span className="ui-sk ui-score">
          <span className="ui-score-value">00</span>
          <span className="ui-score-track" />
        </span>
      </div>
      <p className="ui-topic-card-title">
        <span className="ui-sk ui-sk-text">A topic title that runs long enough to wrap</span>
      </p>
      <p className="ui-topic-card-caption">
        <span className="ui-sk ui-sk-text">A caption line that describes the topic in a sentence or two, about this long.</span>
      </p>
      <div className="ui-topic-card-footer">
        <span className="ui-sk ui-sk-text ui-link">Open source</span>
        <span className="ui-sk ui-sk-text ui-topic-card-date">Today</span>
      </div>
    </div>
  );
}
