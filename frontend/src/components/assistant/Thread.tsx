import { IconMessageChatbot, IconQuote } from "@tabler/icons-react";
import type { AssistantFileRef } from "../../api";
import { Notice } from "../ui/Notice";
import { formatTime } from "../../lib/format";
import { ActivityGroup } from "./ActivityGroup";
import { ConfirmCard } from "./ConfirmCard";
import { SentFiles } from "./FileChips";
import { Markdown } from "./Markdown";
import { PostCards } from "./PostCard";
import { PostListCard } from "./PostListCard";
import { QuestionCard } from "./QuestionCard";
import { parseQuote } from "./quote";
import { TopicsCard, type TopicsCardActions } from "./TopicsCard";
import type { ChatVideos } from "../../lib/useChatVideos";
import type { ApprovedPosts } from "../../lib/useApprovedPosts";
import type { PendingReviews } from "../../lib/usePendingReviews";
import type { ReviewDecision } from "../useReviewDecision";
import { ReviewsCard } from "./ReviewsCard";
import { VideoCaptionCard } from "./VideoCaptionCard";
import { VideosCard } from "./VideosCard";
import type { Segment, Turn } from "./turns";
import type { PostRequests } from "./usePostRequests";

const SUGGESTIONS = [
  "Which topics did we cover in the last two weeks?",
  "Show my pending approval requests",
  "Make a post from this week's best topic",
  "What rules does the notebook say we follow?",
];

interface ThreadActions extends TopicsCardActions {
  /** The question card or "Go ahead?" card waiting at the end of the chat. */
  interactiveQuestionId: number | null;
  interactiveConfirmId: number | null;
  /** An answer or a go-ahead is being sent. */
  answering: boolean;
  onAnswer: (answers: Record<string, string>) => void;
  onDecide: (approved: boolean) => void;
  /** Where the videos in the chat's cards are now, and saving or previewing them. */
  videos: ChatVideos;
  /** The approval requests still waiting, for the pending requests cards. */
  pendingReviews: PendingReviews;
  /** Where the approved posts are now, for the posts cards, and what can be asked for them. */
  approvedPosts: ApprovedPosts;
  postRequests: PostRequests;
  /** Approve and Request changes, in the previews. */
  decision: ReviewDecision;
  /** Asks the Assistant to write a video's caption. */
  onWriteCaption: (videoId: number) => void;
  /** Downloads a file sent in the chat. */
  onOpenFile?: (file: AssistantFileRef) => void;
}

// Files the person sent as their reply to a question or a "Go ahead?" card, under that card.
function ReplyFiles({ files, onOpenFile }: { files?: AssistantFileRef[]; onOpenFile?: (file: AssistantFileRef) => void }) {
  if (!files?.length) return null;
  return (
    <div className="ui-reply-files">
      <span className="ui-reply-files-label">{files.length === 1 ? "You sent a file" : `You sent ${files.length} files`}</span>
      <SentFiles files={files} onOpen={onOpenFile} label="Files sent with the reply" />
    </div>
  );
}

// The person's words; a message about a paragraph they pointed at in the Post tab shows that paragraph first.
function UserText({ text }: { text: string }) {
  const quote = parseQuote(text);
  if (!quote) return <div className="ui-bubble">{text}</div>;
  return (
    <div className="ui-bubble">
      <blockquote className="ui-bubble-quote">
        <span className="ui-bubble-quote-where">
          <IconQuote size={14} stroke={1.75} aria-hidden="true" />
          Post {quote.postId} · Version {quote.version} · Paragraph {quote.paragraph}
        </span>
        <span className="ui-bubble-quote-text">{quote.text}</span>
      </blockquote>
      {quote.rest && <span>{quote.rest}</span>}
    </div>
  );
}

function SegmentView({
  segment,
  interactiveQuestionId,
  interactiveConfirmId,
  answering,
  onAnswer,
  onDecide,
  onOpenFile,
  onMakePost,
  onSelectTopic,
  selectedTopics,
  videos,
  pendingReviews,
  approvedPosts,
  postRequests,
  decision,
  onWriteCaption,
  busy,
}: ThreadActions & { segment: Segment }) {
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
        <>
          <QuestionCard
            key={segment.messageId}
            questions={segment.questions}
            interactive={segment.pending && segment.messageId === interactiveQuestionId}
            busy={answering}
            answers={segment.answers}
            note={segment.note}
            onSubmit={onAnswer}
          />
          <ReplyFiles files={segment.files} onOpenFile={onOpenFile} />
        </>
      );
    case "confirm":
      return (
        <>
          <ConfirmCard
            key={segment.messageId}
            confirm={segment.confirm}
            interactive={segment.pending && segment.messageId === interactiveConfirmId}
            busy={answering}
            onDecide={onDecide}
          />
          <ReplyFiles files={segment.files} onOpenFile={onOpenFile} />
        </>
      );
    case "posts":
      return <PostCards cards={segment.cards} />;
    case "topics":
      return (
        <TopicsCard
          card={segment.card}
          onMakePost={onMakePost}
          onSelectTopic={onSelectTopic}
          selectedTopics={selectedTopics}
          busy={busy}
        />
      );
    case "videos":
      return <VideosCard card={segment.card} videos={videos} onWriteCaption={onWriteCaption} busy={busy} />;
    case "caption":
      return <VideoCaptionCard card={segment.card} videos={videos} />;
    case "reviews":
      return <ReviewsCard card={segment.card} pending={pendingReviews} videos={videos} decision={decision} />;
    case "post_list":
      return <PostListCard card={segment.card} approved={approvedPosts} requests={postRequests} />;
    case "notice":
      return <Notice tone={segment.tone === "error" ? "error" : "info"}>{segment.text}</Notice>;
  }
}

// The chat: the person's messages on the right, the Assistant's turns on the left (its text, what it looked up or
// did, its questions, the actions it asks to take, the posts it made or changed, and any notices).
export function Thread({ turns, ...actions }: ThreadActions & { turns: Turn[] }) {
  return (
    <ol className="ui-thread" aria-label="Messages">
      {turns.map((turn) =>
        turn.kind === "user" ? (
          <li key={turn.key} className="ui-turn" data-role="user">
            <SentFiles files={turn.files} onOpen={actions.onOpenFile} />
            {turn.text && <UserText text={turn.text} />}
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
                <SegmentView key={segment.key} segment={segment} {...actions} />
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
        The Assistant looks up topics, posts, videos and brand assets, reads the files you add, runs the
        Research and Video Agents, makes and edits posts, shows your pending requests, and remembers Marketing's rules
        in the notebook. It asks before it makes a post, sends something for approval, or posts, schedules or removes
        something on LinkedIn; it can't approve anything.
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
