import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Button, Modal } from "@mantine/core";
import { IconStar, IconStarFilled } from "@tabler/icons-react";
import * as api from "../../api";
import { useAuth } from "../../auth/AuthContext";
import { Notice } from "../ui/Notice";
import { ScoreMeter } from "../ui/ScoreMeter";
import { TopicFacts } from "./TopicFacts";

type Rest = Required<Pick<api.AssistantFoundTopic, "caption" | "source_list" | "citations">>;

// Read once per topic while the page is open, so opening it again is instant.
const known = new Map<number, Rest>();

/** The topic's caption and sources: from the card, or read for a card made before cards carried them. */
function useRest(topic: api.AssistantFoundTopic | null): { rest: Rest | null; failed: boolean; retry: () => void } {
  const { token } = useAuth();
  const [, setLoads] = useState(0);
  const [failedId, setFailedId] = useState<number | null>(null);
  const id = topic?.topic_id ?? null;
  const inCard: Rest | null =
    topic?.caption !== undefined
      ? { caption: topic.caption, source_list: topic.source_list ?? [], citations: topic.citations ?? [] }
      : null;
  const rest = inCard ?? (id === null ? null : (known.get(id) ?? null));
  const failed = id !== null && failedId === id;
  const missing = rest === null && !failed;
  useEffect(() => {
    if (id === null || !token || !missing) return;
    let current = true;
    Promise.all([api.getTopic(token, id), api.getTopicSources(id)])
      .then(([t, s]) => {
        known.set(id, { caption: t.caption, source_list: s.sources, citations: s.citations ?? [] });
        if (current) setLoads((n) => n + 1);
      })
      .catch(() => {
        if (current) setFailedId(id);
      });
    return () => {
      current = false;
    };
  }, [id, token, missing]);
  return { rest, failed, retry: () => setFailedId(null) };
}

// One topic of the topics card in a popup over the chat: opened with the eye or the topic's name. It opens at once with
// what the card knows; only an older card's caption and sources are read from the server, while their place shimmers.
export function TopicDialog({
  topic,
  onClose,
  selected,
  canSelect,
  onSelect,
  onMakePost,
  busy,
}: {
  /** The topic shown, or null when the popup is closed. */
  topic: api.AssistantFoundTopic | null;
  onClose: () => void;
  selected: boolean;
  canSelect: boolean;
  onSelect: (selected: boolean) => void;
  onMakePost: () => void;
  /** A reply is being written: no post can be asked for now. */
  busy: boolean;
}) {
  // The last topic stays on screen while the popup closes.
  const [last, setLast] = useState(topic);
  if (topic && topic !== last) setLast(topic);
  const t = topic ?? last;
  const { rest, failed, retry } = useRest(t);
  const Star = selected ? IconStarFilled : IconStar;
  return (
    <Modal
      opened={topic !== null}
      onClose={onClose}
      title={t?.name ?? "Topic"}
      size={620}
      centered
      closeButtonProps={{ "aria-label": "Close the topic" }}
    >
      {t && (
        <div className="ui-topic-popup">
          <div className="ui-found-meta">
            <span>Topic {t.topic_id}</span>
            {t.by_hand ? <span>Added by hand</span> : <ScoreMeter score={t.score} />}
            {t.pillar && <span>{t.pillar}</span>}
            {t.from_web && <span>Found on the web</span>}
          </div>
          {t.review_reason && <Notice tone="warning">Check first: {t.review_reason}</Notice>}
          {rest ? (
            <TopicFacts caption={rest.caption} brief={t.brief} sources={rest.source_list} citations={rest.citations} />
          ) : (
            <>
              <TopicFacts caption="" brief={t.brief} sources={[]} citations={[]} />
              {failed ? (
                <Notice
                  tone="error"
                  action={
                    <Button size="compact-sm" variant="default" onClick={retry}>
                      Retry
                    </Button>
                  }
                >
                  Couldn't load the caption and sources.
                </Notice>
              ) : (
                <div className="ui-topic-popup-wait" aria-busy="true">
                  <span className="sr-only">Loading the caption and sources</span>
                  <span className="ui-sk ui-draft-line" />
                  <span className="ui-sk ui-draft-line" />
                  <span className="ui-sk ui-draft-line" data-short />
                </div>
              )}
            </>
          )}
          <div className="ui-confirm-footer">
            <Button
              variant="default"
              className="ui-found-select"
              aria-pressed={selected}
              disabled={!canSelect}
              leftSection={<Star size={16} aria-hidden="true" />}
              onClick={() => onSelect(!selected)}
            >
              {selected ? "Selected" : "Select"}
            </Button>
            {t.post_id !== null ? (
              <Button component={Link} to={`/content/posts/${t.post_id}`}>
                Open post {t.post_id}
              </Button>
            ) : (
              <Button disabled={busy} onClick={onMakePost}>
                Make a post
              </Button>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}
