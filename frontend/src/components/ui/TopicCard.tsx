import { Chip } from "./Chip";
import { ScoreMeter } from "./ScoreMeter";
import { ExternalLink } from "./ExternalLink";
import { sourceTypeInfo } from "../../lib/sourceType";

// One researched topic: rank, source kind, score, title (2 lines), caption (3 lines),
// "Open source" link and a date label in the footer.
export function TopicCard({
  rank,
  sourceType,
  score,
  title,
  caption,
  link,
  dateLabel,
}: {
  rank: number | null;
  sourceType: string;
  score: number;
  title: string;
  caption: string;
  link?: string | null;
  dateLabel?: string;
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
      <h3 className="ui-topic-card-title" title={title}>
        {title}
      </h3>
      <p className="ui-topic-card-caption">{caption}</p>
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
