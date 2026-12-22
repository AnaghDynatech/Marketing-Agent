import { useState } from "react";
import { Button, TextInput } from "@mantine/core";
import { IconCheck, IconMessageQuestion } from "@tabler/icons-react";
import type { AssistantQuestion } from "../../api";

// The Assistant's questions (ask_user): each with 2-4 options, the recommended one first, and "Other…" for a typed
// answer. While they wait, the person picks and sends (or skips); afterwards the card shows what they answered.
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

  const choose = (qi: number, label: string, multi: boolean) => {
    setPicked((prev) => {
      const now = prev[qi] ?? [];
      if (multi) return { ...prev, [qi]: now.includes(label) ? now.filter((l) => l !== label) : [...now, label] };
      return { ...prev, [qi]: now[0] === label ? [] : [label] };
    });
    if (!multi) setOtherOpen((prev) => ({ ...prev, [qi]: false }));
  };

  const answerOf = (qi: number, q: AssistantQuestion): string => {
    const typed = otherOpen[qi] ? (other[qi] ?? "").trim() : "";
    const chosen = q.multi_select ? (picked[qi] ?? []) : typed ? [] : (picked[qi] ?? []);
    return [...chosen, ...(typed ? [typed] : [])].join(", ");
  };
  const collected = Object.fromEntries(
    questions.map((q, qi) => [q.question, answerOf(qi, q)] as const).filter(([, a]) => a),
  );
  const answeredCount = Object.keys(collected).length;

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

  return (
    <section className="ui-question-card" aria-label="The Assistant's questions">
      <header className="ui-question-head">
        <IconMessageQuestion size={18} stroke={1.75} aria-hidden="true" />
        <span>{questions.length === 1 ? "The Assistant has a question" : `The Assistant has ${questions.length} questions`}</span>
      </header>
      {questions.map((q, qi) => {
        const multi = q.multi_select;
        const chosen = picked[qi] ?? [];
        return (
          <fieldset key={q.question} className="ui-question" disabled={busy}>
            <legend className="ui-question-text">
              <span className="ui-question-header">{q.header}</span>
              {q.question}
              {multi && <span className="ui-question-hint"> Pick any that apply.</span>}
            </legend>
            <div className="ui-question-options" role={multi ? "group" : "radiogroup"} aria-label={q.header}>
              {q.options.map((o) => {
                const on = chosen.includes(o.label) && !(!multi && otherOpen[qi] && (other[qi] ?? "").trim());
                return (
                  <button
                    key={o.label}
                    type="button"
                    role={multi ? "checkbox" : "radio"}
                    aria-checked={on}
                    className="ui-question-option"
                    data-selected={on || undefined}
                    onClick={() => choose(qi, o.label, multi)}
                  >
                    <span className="ui-question-check" aria-hidden="true">
                      {on && <IconCheck size={14} stroke={2.25} />}
                    </span>
                    <span className="ui-question-option-text">
                      <span className="ui-question-option-label">{o.label}</span>
                      {o.description && <span className="ui-question-option-description">{o.description}</span>}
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
                onClick={() => setOtherOpen((prev) => ({ ...prev, [qi]: !prev[qi] }))}
              >
                <span className="ui-question-check" aria-hidden="true">
                  {otherOpen[qi] && <IconCheck size={14} stroke={2.25} />}
                </span>
                <span className="ui-question-option-text">
                  <span className="ui-question-option-label">Other…</span>
                  <span className="ui-question-option-description">Type your own answer</span>
                </span>
              </button>
            </div>
            {otherOpen[qi] && (
              <TextInput
                aria-label={`Your answer: ${q.question}`}
                placeholder="Your answer"
                value={other[qi] ?? ""}
                onChange={(e) => {
                  const value = e.currentTarget.value;
                  setOther((prev) => ({ ...prev, [qi]: value }));
                }}
                maxLength={500}
              />
            )}
          </fieldset>
        );
      })}
      <footer className="ui-question-footer">
        <span className="ui-question-progress">
          {answeredCount} of {questions.length} answered
        </span>
        <Button variant="default" onClick={() => onSubmit?.({})} disabled={busy}>
          Skip
        </Button>
        <Button onClick={() => onSubmit?.(collected)} disabled={busy || answeredCount === 0} loading={busy}>
          Send {answeredCount === 1 && questions.length === 1 ? "answer" : "answers"}
        </Button>
      </footer>
    </section>
  );
}
