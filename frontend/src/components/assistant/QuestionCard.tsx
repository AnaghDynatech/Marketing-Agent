import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Button, TextInput } from "@mantine/core";
import { IconArrowLeft, IconCheck, IconMessageQuestion } from "@tabler/icons-react";
import type { AssistantQuestion } from "../../api";

// How long a picked answer stays in view before the next question comes.
const ADVANCE_MS = 260;

// The Assistant's questions (ask_user), one at a time as in Claude: a row of steps (one per question, then Submit),
// the question, and its options numbered 1, 2, 3… with "Other" for a typed answer. Picking an option of a one-answer
// question moves on to the next one; the last step shows every answer to check and send. Keys: a number picks, ↑ ↓
// move between options, ← → between questions. With one question there are no steps: pick, then Send. Afterwards the
// card shows what was answered.
export function QuestionCard({
  questions,
  interactive,
  busy,
  answers,
  note,
  onSubmit,
}: {
  questions: AssistantQuestion[];
  interactive: boolean;
  busy?: boolean;
  answers?: Record<string, string>;
  note?: string;
  onSubmit?: (answers: Record<string, string>) => void;
}) {
  const [picked, setPicked] = useState<Record<number, string[]>>({});
  const [other, setOther] = useState<Record<number, string>>({});
  const [otherOpen, setOtherOpen] = useState<Record<number, boolean>>({});
  const [step, setStep] = useState(0);
  const card = useRef<HTMLElement>(null);
  const timer = useRef<number | null>(null);
  // The focus was in the card when the step changed: it follows to the new step.
  const follow = useRef(false);
  const many = questions.length > 1;
  const last = many ? questions.length : 0; // the Submit step
  const review = many && step >= questions.length;

  const answerOf = (qi: number): string => {
    const q = questions[qi];
    const typed = otherOpen[qi] ? (other[qi] ?? "").trim() : "";
    const chosen = q.multi_select ? (picked[qi] ?? []) : typed ? [] : (picked[qi] ?? []);
    return [...chosen, ...(typed ? [typed] : [])].join(", ");
  };
  const collected = Object.fromEntries(
    questions.map((q, qi) => [q.question, answerOf(qi)] as const).filter(([, a]) => a),
  );
  const answeredCount = Object.keys(collected).length;

  useEffect(
    () => () => {
      if (timer.current !== null) window.clearTimeout(timer.current);
    },
    [],
  );

  // A question waiting at the end of the chat takes the keys (a number picks), as Claude's do.
  useEffect(() => {
    if (interactive) card.current?.querySelector<HTMLElement>("[data-step-focus]")?.focus({ preventScroll: true });
  }, [interactive]);

  // The focus follows the step when it was in the card (it is never taken from the message box). It is noted before
  // the step changes: the question it was on is gone by the time this runs.
  useEffect(() => {
    if (follow.current) card.current?.querySelector<HTMLElement>("[data-step-focus]")?.focus();
    follow.current = false;
  }, [step]);

  const toStep = (n: number) => {
    follow.current = Boolean(card.current?.contains(document.activeElement));
    setStep(Math.max(0, Math.min(n, last)));
  };

  const go = (n: number) => {
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = null;
    toStep(n);
  };

  const choose = (qi: number, label: string, multi: boolean) => {
    if (multi) {
      setPicked((prev) => {
        const now = prev[qi] ?? [];
        return { ...prev, [qi]: now.includes(label) ? now.filter((l) => l !== label) : [...now, label] };
      });
      return;
    }
    setPicked((prev) => ({ ...prev, [qi]: [label] }));
    setOtherOpen((prev) => ({ ...prev, [qi]: false }));
    if (many) {
      if (timer.current !== null) window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => {
        timer.current = null;
        toStep(qi + 1);
      }, ADVANCE_MS);
    }
  };

  const toggleOther = (qi: number, multi: boolean) => {
    const opening = !otherOpen[qi];
    setOtherOpen((prev) => ({ ...prev, [qi]: opening }));
    if (opening && !multi) setPicked((prev) => ({ ...prev, [qi]: [] }));
  };

  if (!interactive) {
    const given = answers ?? {};
    return (
      <section className="ui-question-card" data-answered aria-label="The Assistant's questions">
        <header className="ui-question-head">
          <IconMessageQuestion size={18} stroke={1.75} aria-hidden="true" />
          <span>{Object.keys(given).length || note ? "You answered" : "Questions skipped"}</span>
        </header>
        <dl className="ui-question-answers">
          {questions.map((q) => (
            <div key={q.question} className="ui-question-answer">
              <dt>{q.question}</dt>
              <dd>{given[q.question] || "No answer"}</dd>
            </div>
          ))}
          {note && (
            <div className="ui-question-answer">
              <dt>Your note</dt>
              <dd>{note}</dd>
            </div>
          )}
        </dl>
      </section>
    );
  }

  const qi = Math.min(step, questions.length - 1);
  const q = questions[qi];
  const multi = q.multi_select;
  const chosen = picked[qi] ?? [];
  const typedOther = (other[qi] ?? "").trim();
  const isOn = (label: string) => chosen.includes(label) && !(!multi && otherOpen[qi] && typedOther);
  const anyOn = q.options.some((o) => isOn(o.label)) || Boolean(otherOpen[qi]);

  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    if (busy || e.altKey || e.ctrlKey || e.metaKey) return;
    const target = e.target as HTMLElement;
    if (target.tagName === "INPUT") {
      // The typed answer: Enter moves on to the next question, or sends the answer when there is only one.
      if (e.key === "Enter" && typedOther) {
        e.preventDefault();
        if (many) go(qi + 1);
        else onSubmit?.(collected);
      }
      return;
    }
    if (many && e.key === "ArrowRight") {
      e.preventDefault();
      go(step + 1);
      return;
    }
    if (many && e.key === "ArrowLeft") {
      e.preventDefault();
      go(step - 1);
      return;
    }
    if (review) return;
    if (/^[1-9]$/.test(e.key)) {
      const k = Number(e.key);
      if (k <= q.options.length) {
        e.preventDefault();
        choose(qi, q.options[k - 1].label, multi);
      } else if (k === q.options.length + 1) {
        e.preventDefault();
        toggleOther(qi, multi);
      }
      return;
    }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      const options = [...(card.current?.querySelectorAll<HTMLElement>(".ui-question-option") ?? [])];
      const at = options.indexOf(document.activeElement as HTMLElement);
      if (at < 0) return;
      e.preventDefault();
      options[(at + (e.key === "ArrowDown" ? 1 : -1) + options.length) % options.length].focus();
    }
  };

  const send = (
    <Button onClick={() => onSubmit?.(collected)} disabled={busy || answeredCount === 0} loading={busy} data-step-focus={review || undefined}>
      Send {questions.length === 1 ? "answer" : "answers"}
    </Button>
  );

  return (
    <section ref={card} className="ui-question-card" aria-label="The Assistant's questions" onKeyDown={onKeyDown}>
      <header className="ui-question-head">
        <IconMessageQuestion size={18} stroke={1.75} aria-hidden="true" />
        <span>{many ? `The Assistant has ${questions.length} questions` : "The Assistant has a question"}</span>
      </header>

      {many && (
        <ol className="ui-qsteps" aria-label="Questions">
          {questions.map((item, i) => {
            const done = Boolean(answerOf(i));
            return (
              <li key={item.question}>
                <button
                  type="button"
                  className="ui-qstep"
                  aria-current={step === i ? "step" : undefined}
                  data-done={done || undefined}
                  disabled={busy}
                  onClick={() => go(i)}
                >
                  <span className="ui-qstep-mark" aria-hidden="true">
                    {done ? <IconCheck size={12} stroke={2.75} /> : i + 1}
                  </span>
                  <span className="ui-qstep-label">{item.header || `Question ${i + 1}`}</span>
                  {done && <span className="sr-only"> (answered)</span>}
                </button>
              </li>
            );
          })}
          <li>
            <button
              type="button"
              className="ui-qstep"
              aria-current={review ? "step" : undefined}
              disabled={busy}
              onClick={() => go(last)}
            >
              <span className="ui-qstep-label">Submit</span>
            </button>
          </li>
        </ol>
      )}

      {review ? (
        <div className="ui-question-review">
          <p className="ui-question-text">Check your answers, then send them.</p>
          <dl className="ui-question-answers">
            {questions.map((item, i) => (
              <div key={item.question} className="ui-question-answer" data-reviewed>
                <dt>{item.question}</dt>
                <dd>{answerOf(i) || <span className="ui-question-none">No answer</span>}</dd>
                <Button variant="subtle" size="compact-sm" onClick={() => go(i)} disabled={busy}>
                  Change
                </Button>
              </div>
            ))}
          </dl>
        </div>
      ) : (
        <fieldset key={qi} className="ui-question" disabled={busy}>
          <legend className="ui-question-text">
            {q.question}
            {multi && <span className="ui-question-hint"> Pick any that apply.</span>}
          </legend>
          <div className="ui-question-options" role={multi ? "group" : "radiogroup"} aria-label={q.header || q.question}>
            {q.options.map((o, oi) => {
              const on = isOn(o.label);
              return (
                <button
                  key={o.label}
                  type="button"
                  role={multi ? "checkbox" : "radio"}
                  aria-checked={on}
                  className="ui-question-option"
                  data-selected={on || undefined}
                  data-step-focus={on || (!anyOn && oi === 0) || undefined}
                  onClick={() => choose(qi, o.label, multi)}
                >
                  <span className="ui-question-key" aria-hidden="true">
                    {oi + 1}
                  </span>
                  <span className="ui-question-option-text">
                    <span className="ui-question-option-label">{o.label}</span>
                    {o.description && <span className="ui-question-option-description">{o.description}</span>}
                  </span>
                  <span className="ui-question-tick" aria-hidden="true">
                    {on && <IconCheck size={16} stroke={2.25} />}
                  </span>
                </button>
              );
            })}
            <button
              type="button"
              role={multi ? "checkbox" : "radio"}
              aria-checked={Boolean(otherOpen[qi])}
              className="ui-question-option"
              data-selected={otherOpen[qi] || undefined}
              data-step-focus={(!multi && otherOpen[qi] && !typedOther) || undefined}
              onClick={() => toggleOther(qi, multi)}
            >
              <span className="ui-question-key" aria-hidden="true">
                {q.options.length + 1}
              </span>
              <span className="ui-question-option-text">
                <span className="ui-question-option-label">Other</span>
                <span className="ui-question-option-description">Type your own answer</span>
              </span>
              <span className="ui-question-tick" aria-hidden="true">
                {otherOpen[qi] && <IconCheck size={16} stroke={2.25} />}
              </span>
            </button>
          </div>
          {otherOpen[qi] && (
            <TextInput
              autoFocus
              aria-label={`Your answer: ${q.question}`}
              placeholder={many ? "Your answer, then Enter for the next question" : "Your answer"}
              value={other[qi] ?? ""}
              onChange={(e) => {
                const value = e.currentTarget.value;
                setOther((prev) => ({ ...prev, [qi]: value }));
              }}
              maxLength={500}
            />
          )}
        </fieldset>
      )}

      <footer className="ui-question-footer">
        {many && (
          <Button
            variant="subtle"
            leftSection={<IconArrowLeft size={16} stroke={1.75} aria-hidden="true" />}
            onClick={() => go(step - 1)}
            disabled={busy || step === 0}
          >
            Back
          </Button>
        )}
        <span className="ui-question-progress">
          {review
            ? `${answeredCount} of ${questions.length} answered`
            : many
              ? `Question ${qi + 1} of ${questions.length} · press 1–${q.options.length + 1} to pick`
              : `Press 1–${q.options.length + 1} to pick`}
        </span>
        <Button variant="default" onClick={() => onSubmit?.({})} disabled={busy}>
          Skip
        </Button>
        {many && !review ? (
          <Button onClick={() => go(step + 1)} disabled={busy}>
            {qi === questions.length - 1 ? "Review" : "Next"}
          </Button>
        ) : (
          send
        )}
      </footer>
    </section>
  );
}
