import type { NotInVideo } from "../api";
import { Notice } from "./ui/Notice";

const WORD = "[\\p{L}\\p{N}_]";

function pattern(marks: NotInVideo[]): RegExp {
  const parts = marks
    .map((m) => m.text)
    .sort((a, b) => b.length - a.length)
    .map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  return new RegExp(`(?<!${WORD})(${parts.join("|")})(?!${WORD})`, "gu");
}

/** The marks whose words are still in the text. */
function marksIn(text: string, marks: NotInVideo[] | undefined): NotInVideo[] {
  return (marks ?? []).filter((m) => m.text && pattern([m]).test(text));
}

/** A video's caption with the words that aren't from the video highlighted. */
export function MarkedCaption({
  text,
  marks,
  className,
}: {
  text: string;
  marks: NotInVideo[] | undefined;
  className?: string;
}) {
  const shown = marksIn(text, marks);
  if (!shown.length) return <p className={className}>{text}</p>;
  return (
    <p className={className}>
      {text.split(pattern(shown)).map((part, i) =>
        i % 2 ? (
          <mark key={i} className="ui-not-in-video">
            {part}
          </mark>
        ) : (
          part
        ),
      )}
    </p>
  );
}

/** Which words of the caption aren't from the video, and why: to check before it is posted (`before`: or sent, or approved). Nothing when there are none. */
export function NotInVideoNotice({
  text,
  marks,
  before = "post",
}: {
  text: string;
  marks: NotInVideo[] | undefined;
  before?: "post" | "send" | "approve";
}) {
  const shown = marksIn(text, marks);
  if (!shown.length) return null;
  return (
    <Notice tone="warning" title={`Not from the video: check before you ${before}`}>
      <ul className="ui-not-in-video-list">
        {shown.map((m) => (
          <li key={m.text}>
            <mark className="ui-not-in-video">{m.text}</mark> {m.why}
          </li>
        ))}
      </ul>
    </Notice>
  );
}
