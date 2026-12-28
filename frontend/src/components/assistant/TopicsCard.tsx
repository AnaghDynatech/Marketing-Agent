import { useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@mantine/core";
import { IconAlertTriangle, IconArrowRight, IconBulb, IconEye, IconStar, IconStarFilled, IconTelescope } from "@tabler/icons-react";
import type { AssistantFoundTopic, AssistantTopicsCard } from "../../api";
import { formatDate } from "../../lib/format";
import { ExternalLink } from "../ui/ExternalLink";
import { IconButton } from "../ui/IconButton";
import { ScoreMeter } from "../ui/ScoreMeter";
import { TopicDialog } from "./TopicDialog";

export interface TopicsCardActions {
  /** Asks the Assistant for a post from the topic (it shows its "Go ahead?" card first). */
  onMakePost: (topicId: number) => void;
  /** Selects a topic the person likes, or takes it off. */
  onSelectTopic: (topicId: number, selected: boolean) => void;
  /** The topics the person selected, in any chat; null until they are loaded. */
  selectedTopics: ReadonlySet<number> | null;
  /** A reply is being written: nothing can be sent now. */
  busy: boolean;
}

function title({ made, ist_date, total }: AssistantTopicsCard, shown: number): string {
  const count = `${shown} topic${shown === 1 ? "" : "s"}`;
  if (made === "selected") return `Your selected topics: ${shown}`;
  if (made === "all") return `All topics: ${total ?? shown}`;
  if (made === "matching") return `${total ?? shown} topic${(total ?? shown) === 1 ? "" : "s"}`;
  if (made === "today") return `Today's research: ${count}`;
  if (made === "earlier") return `${count} from the last good run, ${formatDate(ist_date)}`;
  return `Found ${count}`;
}

function TopicRow({
  topic: t,
  rank,
  onMakePost,
  onView,
  onSelectTopic,
  selectedTopics,
  busy,
}: TopicsCardActions & { topic: AssistantFoundTopic; rank: number; onView: () => void }) {
  const from = t.source_name || "Source";
  const selected = selectedTopics?.has(t.topic_id) ?? false;
  const Star = selected ? IconStarFilled : IconStar;
  return (
    <li className="ui-found-row">
      <span className="ui-found-rank" aria-hidden="true">
        {rank}
      </span>
      <div className="ui-found-text">
        <button type="button" className="ui-found-name" onClick={onView}>
          {t.name}
        </button>
        <p className="ui-found-brief">{t.brief}</p>
        <div className="ui-found-meta">
          {t.by_hand ? <span>Added by hand</span> : <ScoreMeter score={t.score} />}
          {t.pillar && <span>{t.pillar}</span>}
          {t.source_link && (
            <ExternalLink href={t.source_link} size="sm">
              {from}
            </ExternalLink>
          )}
          {t.sources > 1 && <span>{t.sources} sources</span>}
          {t.from_web && <span>Found on the web</span>}
          {t.made_on && <span>{formatDate(t.made_on)}</span>}
        </div>
        {t.review_reason && (
          <p className="ui-found-review">
            <IconAlertTriangle size={14} stroke={1.75} aria-hidden="true" />
            Check first: {t.review_reason}
          </p>
        )}
      </div>
      <div className="ui-found-action">
        <IconButton label="View topic" aria-label={`View ${t.name}`} onClick={onView}>
          <IconEye size={18} stroke={1.75} aria-hidden="true" />
        </IconButton>
        <div className="ui-found-buttons">
          <Button
            variant="default"
            size="compact-sm"
            className="ui-found-select"
            aria-pressed={selected}
            aria-label={`Select ${t.name}`}
            disabled={selectedTopics === null}
            leftSection={<Star size={14} aria-hidden="true" />}
            onClick={() => onSelectTopic(t.topic_id, !selected)}
          >
            {selected ? "Selected" : "Select"}
          </Button>
          {t.post_id !== null ? (
            <Button
              component={Link}
              to={`/content/posts/${t.post_id}`}
              variant="default"
              size="compact-sm"
              aria-label={`Open post ${t.post_id}, made from ${t.name}`}
            >
              Open post {t.post_id}
            </Button>
          ) : (
            <Button
              variant="default"
              size="compact-sm"
              disabled={busy}
              onClick={() => onMakePost(t.topic_id)}
              aria-label={`Make a post from ${t.name}`}
            >
              Make a post
            </Button>
          )}
        </div>
      </div>
    </li>
  );
}

// Every topic of a Research Agent run in the chat, best score first: what it is, how it scored and where it came from,
// with buttons to select it (the topics the person likes) and to make a post from it. The eye (or its
// name) opens it in a popup, in full with all its sources. The "selected" card shows only what is selected now:
// a topic taken off leaves it. The card with every topic in the app is long, so its list scrolls inside the card.
export function TopicsCard({ card, ...actions }: TopicsCardActions & { card: AssistantTopicsCard }) {
  const { selectedTopics } = actions;
  const [viewing, setViewing] = useState<AssistantFoundTopic | null>(null);
  const own = card.made === "selected";
  const stored = card.made === "all" || card.made === "matching";
  const topics = own && selectedTopics ? card.topics.filter((t) => selectedTopics.has(t.topic_id)) : card.topics;
  const count = own ? 0 : card.topics.filter((t) => selectedTopics?.has(t.topic_id)).length;
  const heading = title(card, topics.length);
  const HeadIcon = own ? IconStar : stored ? IconBulb : IconTelescope;
  const eyebrow = own
    ? "Only you see these"
    : stored
      ? `${card.industry} · Newest first`
      : `Research Agent · ${card.industry} · ${formatDate(card.ist_date)}`;
  return (
    <section className="ui-found" aria-label={heading}>
      <header className="ui-found-head">
        <span className="ui-tile" data-size="sm" aria-hidden="true">
          <HeadIcon size={16} stroke={1.75} />
        </span>
        <div className="ui-found-head-text">
          <span className="ui-found-eyebrow">
            {eyebrow}
            {count > 0 && ` · ${count} selected`}
          </span>
          <h3 className="ui-found-title">{heading}</h3>
        </div>
        <Button
          component={Link}
          to="/topics"
          variant="default"
          size="compact-sm"
          rightSection={<IconArrowRight size={14} stroke={1.75} aria-hidden="true" />}
        >
          Topics page
        </Button>
      </header>
      {card.notes.length > 0 && (
        <ul className="ui-found-notes">
          {card.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
      <ol className="ui-found-list" data-scroll={stored || undefined}>
        {topics.map((t, i) => (
          <TopicRow key={t.topic_id} topic={t} rank={own ? i + 1 : t.rank} onView={() => setViewing(t)} {...actions} />
        ))}
      </ol>
      {topics.length === 0 && (
        <p className="ui-found-empty">You took all of these off. Press Select beside a topic to add it again.</p>
      )}
      <TopicDialog
        topic={viewing}
        onClose={() => setViewing(null)}
        selected={viewing !== null && (selectedTopics?.has(viewing.topic_id) ?? false)}
        canSelect={selectedTopics !== null}
        onSelect={(selected) => viewing && actions.onSelectTopic(viewing.topic_id, selected)}
        onMakePost={() => {
          if (!viewing) return;
          setViewing(null);
          actions.onMakePost(viewing.topic_id);
        }}
        busy={actions.busy}
      />
    </section>
  );
}
