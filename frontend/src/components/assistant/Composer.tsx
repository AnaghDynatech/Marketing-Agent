import { forwardRef, useState } from "react";
import { Button, Textarea } from "@mantine/core";
import { IconPlayerStopFilled, IconSend2 } from "@tabler/icons-react";

const MAX_CHARS = 20_000;

// Where the person writes. Enter sends, Shift+Enter starts a new line. While the Assistant is answering, Stop
// takes the place of Send; while it waits for answers, what is typed here is taken as the answer.
export const Composer = forwardRef<
  HTMLTextAreaElement,
  {
    streaming: boolean;
    sending: boolean;
    waitingForAnswers: boolean;
    stopping: boolean;
    onSend: (text: string) => Promise<boolean>;
    onStop: () => void;
  }
>(function Composer({ streaming, sending, waitingForAnswers, stopping, onSend, onStop }, ref) {
  const [text, setText] = useState("");
  const blocked = streaming || sending;
  const canSend = !blocked && text.trim().length > 0 && text.length <= MAX_CHARS;

  const send = async () => {
    if (!canSend) return;
    if (await onSend(text.trim())) setText("");
  };

  return (
    <form
      className="ui-composer"
      onSubmit={(e) => {
        e.preventDefault();
        void send();
      }}
    >
      <Textarea
        ref={ref}
        className="ui-composer-input"
        aria-label="Message to the Assistant"
        placeholder={
          waitingForAnswers
            ? "Answer above, or type your answer here…"
            : "Ask about topics, posts, videos or brand assets…"
        }
        autosize
        minRows={1}
        maxRows={8}
        value={text}
        onChange={(e) => setText(e.currentTarget.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            void send();
          }
        }}
        error={text.length > MAX_CHARS ? `At most ${MAX_CHARS.toLocaleString()} characters.` : undefined}
      />
      {streaming ? (
        <Button
          type="button"
          variant="danger"
          leftSection={<IconPlayerStopFilled size={16} aria-hidden="true" />}
          onClick={onStop}
          loading={stopping}
        >
          Stop
        </Button>
      ) : (
        <Button
          type="submit"
          leftSection={<IconSend2 size={18} stroke={1.75} aria-hidden="true" />}
          disabled={!canSend}
          loading={sending}
        >
          Send
        </Button>
      )}
      <p className="ui-composer-hint">
        Enter to send · Shift+Enter for a new line · The Assistant only looks things up; it can't change, approve or
        post anything.
      </p>
    </form>
  );
});
