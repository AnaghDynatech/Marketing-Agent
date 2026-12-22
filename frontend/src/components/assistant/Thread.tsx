import { IconMessageChatbot } from "@tabler/icons-react";
import { Notice } from "../ui/Notice";
import { formatTime } from "../../lib/format";
import { ActivityGroup } from "./ActivityGroup";
import { Markdown } from "./Markdown";
import { QuestionCard } from "./QuestionCard";
import type { Segment, Turn } from "./turns";

const SUGGESTIONS = [
  "Which topics did we cover in the last two weeks?",
  "What is waiting for approval right now?",
  "Have we posted about Copilot in Business Central?",
  "What rules does the notebook say we follow?",
];

function SegmentView({
  segment,
  interactiveQuestionId,
  answering,
  onAnswer,
}: {
  segment: Segment;
  interactiveQuestionId: number | null;
  answering: boolean;
  onAnswer: (answers: Record<string, string>) => void;
}) {
  switch (segment.kind) {
    case "text":
      if (segment.streaming && !segment.text) {
        return (
          <p className="ui-thinking" role="status">
            <span className="ui-thinking-dots" aria-hidden="true">
              <span />
              <span />
              <span />
            </span>
            Thinking…
          </p>
        );
      }
      return (
        <div className="ui-turn-text" data-streaming={segment.streaming || undefined}>
          <Markdown text={segment.text} />
          {segment.stopped && <p className="ui-turn-stopped">Stopped before the end.</p>}
        </div>
      );
    case "activity":
      return <ActivityGroup rows={segment.rows} />;
    case "questions":
      return (
        <QuestionCard
          key={segment.messageId}
          questions={segment.questions}
          interactive={segment.pending && segment.messageId === interactiveQuestionId}
          busy={answering}
          answers={segment.answers}
          note={segment.note}
          onSubmit={onAnswer}
        />
      );
    case "notice":
      return <Notice tone={segment.tone === "error" ? "error" : "info"}>{segment.text}</Notice>;
  }
}

// The chat: the person's messages on the right, the Assistant's turns on the left (its text, what it looked up, its
// questions and any notices).
export function Thread({
  turns,
  interactiveQuestionId,
  answering,
  onAnswer,
}: {
  turns: Turn[];
  interactiveQuestionId: number | null;
  answering: boolean;
  onAnswer: (answers: Record<string, string>) => void;
}) {
  return (
    <ol className="ui-thread" aria-label="Messages">
      {turns.map((turn) =>
        turn.kind === "user" ? (
          <li key={turn.key} className="ui-turn" data-role="user">
            <div className="ui-bubble">{turn.text}</div>
            {turn.at && <time className="ui-turn-time" dateTime={turn.at}>{formatTime(turn.at)}</time>}
          </li>
        ) : (
          <li key={turn.key} className="ui-turn" data-role="assistant">
            <span className="ui-turn-avatar" aria-hidden="true">
              <IconMessageChatbot size={18} stroke={1.75} />
            </span>
            <div className="ui-turn-body">
              <span className="sr-only">Assistant:</span>
              {turn.segments.map((segment) => (
                <SegmentView
                  key={segment.key}
                  segment={segment}
                  interactiveQuestionId={interactiveQuestionId}
                  answering={answering}
                  onAnswer={onAnswer}
                />
              ))}
            </div>
          </li>
        ),
      )}
    </ol>
  );
}

// A chat with nothing in it yet: what the Assistant can do, and a few questions to start with.
export function ThreadWelcome({ onPick, disabled }: { onPick: (text: string) => void; disabled?: boolean }) {
  return (
    <div className="ui-thread-welcome">
      <span className="ui-tile" aria-hidden="true">
        <IconMessageChatbot size={22} stroke={1.75} />
      </span>
      <h2 className="ui-thread-welcome-title">Ask about your marketing work</h2>
      <p className="ui-thread-welcome-text">
        The Assistant looks up topics, posts, videos and brand assets for you, and remembers Marketing's rules in the
        notebook. It can't change, approve or post anything.
      </p>
      <ul className="ui-suggestions" aria-label="Questions to start with">
        {SUGGESTIONS.map((s) => (
          <li key={s}>
            <button type="button" className="ui-suggestion" onClick={() => onPick(s)} disabled={disabled}>
              {s}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
