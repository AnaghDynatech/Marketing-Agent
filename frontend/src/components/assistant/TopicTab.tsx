import { useEffect, useState } from "react";
import { Button, Select } from "@mantine/core";
import { IconBulb } from "@tabler/icons-react";
import * as api from "../../api";
import { useAuth } from "../../auth/AuthContext";
import { formatDate } from "../../lib/format";
import { sourceTypeInfo } from "../../lib/sourceType";
import { Chip } from "../ui/Chip";
import { EmptyPanel } from "../ui/EmptyPanel";
import { ExternalLink } from "../ui/ExternalLink";
import { Notice } from "../ui/Notice";
import { ScoreMeter } from "../ui/ScoreMeter";
import { TopicFacts } from "./TopicFacts";

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

interface Loaded {
  id: number;
  topic: api.TopicListItem;
  sources: api.TopicSources | null;
}

/** The browser's copy of a topic, shown while the server is asked; null without one. */
function peekLoaded(topicId: number | null): Loaded | null {
  const topic = topicId === null ? null : api.peekTopic(topicId);
  return topic && { id: topic.data.id, topic: topic.data, sources: api.peekTopicSources(topic.data.id)?.data ?? null };
}

// The Topic tab of the work panel: the topic the chat is on (the one a post is made from, or the one the Assistant
// looked at last), in full: its caption and brief with the sources each sentence is taken from, and its sources.
export function TopicTab({
  topics,
  topicId,
  onSelectTopic,
}: {
  /** Topics this chat touched, the latest last. */
  topics: number[];
  topicId: number | null;
  onSelectTopic: (topicId: number) => void;
}) {
  const { token } = useAuth();
  const [loaded, setLoaded] = useState(() => peekLoaded(topicId));
  const [openedFor, setOpenedFor] = useState(topicId);
  if (openedFor !== topicId) {
    setOpenedFor(topicId);
    setLoaded(peekLoaded(topicId));
  }
  const [error, setError] = useState<{ id: number; text: string; gone: boolean } | null>(null);
  const [reloads, setReloads] = useState(0);

  useEffect(() => {
    if (topicId === null || !token) return;
    let current = true;
    Promise.all([api.getTopic(token, topicId), api.getTopicSources(topicId).catch(() => null)])
      .then(([topic, sources]) => {
        if (!current) return;
        setLoaded({ id: topicId, topic, sources });
        setError(null);
      })
      .catch((e) => {
        if (!current) return;
        setLoaded(null); // a copy is not left on screen as if the server had answered
        setError({ id: topicId, text: errorText(e), gone: e instanceof api.ApiError && e.status === 404 });
      });
    return () => {
      current = false;
    };
  }, [topicId, token, reloads]);

  if (topicId === null) {
    return (
      <EmptyPanel
        compact
        icon={IconBulb}
        title="No topic in this chat yet"
        description="Ask about a topic, or have the Assistant make a post from one. The topic it uses shows here with its sources."
      />
    );
  }

  const shown = loaded?.id === topicId ? loaded : null;
  if (!shown) {
    if (error?.id === topicId && error.gone) {
      return (
        <EmptyPanel
          compact
          icon={IconBulb}
          title={`Topic ${topicId} was deleted`}
          description="It is no longer on the Topics page."
        />
      );
    }
    if (error?.id === topicId) {
      return (
        <Notice
          tone="error"
          action={
            <Button size="compact-sm" variant="default" onClick={() => setReloads((n) => n + 1)}>
              Retry
            </Button>
          }
        >
          Couldn't load topic {topicId}. {error.text}
        </Notice>
      );
    }
    return (
      <div className="ui-wp-topic" aria-busy="true">
        <span className="ui-sk ui-sk-text ui-wp-eyebrow">Topic 000 · Industry</span>
        <span className="ui-sk ui-sk-text ui-wp-title">A topic title that takes a line or two to read</span>
        <span className="ui-sk ui-wp-sk-block" />
        <span className="ui-sk ui-wp-sk-block" />
      </div>
    );
  }

  const { topic, sources } = shown;
  const source = sourceTypeInfo(topic.source_type);
  const SourceIcon = source.icon;
  const list = sources?.sources ?? [];
  const citations = sources?.citations ?? [];
  const date = formatDate(topic.ist_date ?? topic.created_at, "");

  return (
    <div className="ui-wp-topic">
      {topics.length > 1 && (
        <Select
          className="ui-wp-switch"
          aria-label="Topic shown"
          size="sm"
          allowDeselect={false}
          value={String(topicId)}
          data={[...topics].reverse().map((t) => ({
            value: String(t),
            label: t === topic.id ? `Topic ${t} · ${topic.topic_name}` : `Topic ${t}`,
          }))}
          onChange={(v) => v && onSelectTopic(Number(v))}
        />
      )}

      <header className="ui-wp-head">
        <div className="ui-wp-head-text">
          <span className="ui-wp-eyebrow">
            Topic {topic.id} · {topic.industry}
          </span>
          <h3 className="ui-wp-title">{topic.topic_name}</h3>
        </div>
      </header>

      <div className="ui-wp-chips">
        <Chip icon={<SourceIcon size={14} stroke={1.75} aria-hidden="true" />}>{source.label}</Chip>
        <ScoreMeter score={topic.score} />
        {date && <span className="ui-wp-date">{date}</span>}
      </div>
      {topic.is_own_topic && topic.author_name && <p className="ui-wp-hint">Added by hand by {topic.author_name}.</p>}

      <TopicFacts caption={topic.caption} brief={topic.short_brief} sources={list} citations={citations} />

      {topic.source_link && (
        <div className="ui-wp-actions">
          <ExternalLink href={topic.source_link}>Open the main source</ExternalLink>
        </div>
      )}
    </div>
  );
}
