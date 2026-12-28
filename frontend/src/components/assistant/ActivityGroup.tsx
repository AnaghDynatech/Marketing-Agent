import { useId, useLayoutEffect, useRef, useState } from "react";
import { Collapse, Loader } from "@mantine/core";
import { IconAlertCircle, IconChevronDown, IconCircleCheck, IconCircleDashed, IconPencil } from "@tabler/icons-react";
import type { AssistantStep } from "../../api";
import { ACTION_TOOLS, type LiveDraft } from "../../lib/agentStream";
import { clock, useNow } from "./clock";
import type { ActivityRow } from "./turns";
import { useTyped } from "./typing";

function RowIcon({ status }: { status: ActivityRow["status"] }) {
  if (status === "running") return <Loader size={14} aria-hidden="true" className="ui-activity-spinner" />;
  if (status === "ok") return <IconCircleCheck size={16} stroke={1.75} aria-hidden="true" />;
  if (status === "error") return <IconAlertCircle size={16} stroke={1.75} aria-hidden="true" />;
  return <IconCircleDashed size={16} stroke={1.75} aria-hidden="true" />;
}

const STATUS_WORD: Record<ActivityRow["status"], string> = {
  running: "Working",
  ok: "Done",
  error: "Didn't work",
  not_run: "Not run",
};

// A running row shows how long it has taken once that is worth saying (look-ups finish within a second or two).
const SHOW_TIME_AFTER_MS = 3_000;

function headline(rows: ActivityRow[]): string {
  const running = rows.find((r) => r.status === "running");
  if (running) return `${running.label}…`;
  if (rows.length === 1) return rows[0].summary ? `${rows[0].label} · ${rows[0].summary}` : rows[0].label;
  const failed = rows.filter((r) => r.status === "error").length;
  const verb = rows.some((r) => r.name && ACTION_TOOLS.has(r.name)) ? "Worked" : "Looked things up";
  return `${verb} in ${rows.length} steps${failed ? ` (${failed} didn't work)` : ""}`;
}

function Elapsed({ row, now }: { row: ActivityRow; now: number }) {
  if (row.status !== "running" || row.startedAt === undefined) return null;
  const ms = now - row.startedAt;
  if (ms < SHOW_TIME_AFTER_MS) return null;
  return (
    <span className="ui-activity-elapsed">
      <span className="sr-only">Running for </span>
      {clock(ms)}
    </span>
  );
}

/** What the box above an edit's words says while it is written, and once it is. */
function draftLabel(draft: LiveDraft, done: boolean): string {
  if (done) return "Written · checking it and saving";
  const what = draft.paragraph !== null ? `paragraph ${draft.paragraph}` : "the caption";
  // The first answer broke a caption rule: the editor writes it once more, told what to fix.
  if (draft.fixing) return `Fixing: ${draft.fixing} · writing ${what} again`;
  return `Writing ${what}${draft.newVersion ? " as a new version" : ""}`;
}

// An edit's new words as the editor writes them, under its row: the paragraph (or the caption) grows word by word
// with a caret at the end, as a reply does. The words come in bursts, so each burst is typed out (the Post tab types
// them the same way). Before the first words come, two shimmering lines hold the place.
function DraftBox({ draft }: { draft: LiveDraft }) {
  const box = useRef<HTMLDivElement>(null);
  const text = useTyped(draft.text);
  const done = draft.done && text === draft.text;
  // Keep the newest words in view when the text is longer than the box.
  useLayoutEffect(() => {
    const el = box.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [text]);
  return (
    <div className="ui-draft" data-done={done || undefined}>
      <p className="ui-draft-head" aria-live="polite">
        <IconPencil size={14} stroke={1.75} aria-hidden="true" />
        {draftLabel(draft, done)}
        {!done && "…"}
      </p>
      <div className="ui-draft-text" ref={box}>
        {text ? (
          <>
            {text}
            {!done && <span className="ui-write-caret" aria-hidden="true" />}
          </>
        ) : (
          <span className="ui-draft-waiting" aria-hidden="true">
            <span className="ui-sk ui-draft-line" />
            <span className="ui-sk ui-draft-line" data-short />
          </span>
        )}
      </div>
    </div>
  );
}

// The steps the Content or Research Agent went through, each with what came out of it. While it works, a step appears
// when it starts and is ticked once the next begins; afterwards the whole list is in the opened row.
function Steps({ steps, status }: { steps: AssistantStep[]; status: ActivityRow["status"] }) {
  const live = status === "running";
  return (
    <ol className="ui-steps" aria-label="Steps of the run" aria-live={live ? "polite" : undefined}>
      {steps.map(({ text, note }, i) => {
        const state = i === steps.length - 1 ? status : "ok";
        return (
          <li key={i} className="ui-steps-item" data-status={state}>
            <span className="ui-steps-icon">
              <RowIcon status={state} />
            </span>
            <span className="ui-steps-text">
              {text}
              <span className="sr-only">, {STATUS_WORD[state].toLowerCase()}</span>
              {note && <span className="ui-steps-note">{note}</span>}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

// What the Assistant did between its words: one row per tool call ("Searching posts for “copilot”" · "Found 3
// posts"). Folded to one line; open it to see every step. A step still running shows how long it has taken.
export function ActivityGroup({ rows }: { rows: ActivityRow[] }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const running = rows.some((r) => r.status === "running");
  const failed = rows.some((r) => r.status === "error");
  const now = useNow(running && rows.some((r) => r.startedAt !== undefined));
  const current = rows.find((r) => r.status === "running");
  const status: ActivityRow["status"] = running ? "running" : failed ? "error" : "ok";
  return (
    <div className="ui-activity" data-status={status} data-open={open || undefined}>
      <button
        type="button"
        className="ui-activity-toggle"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="ui-activity-icon">
          <RowIcon status={status} />
        </span>
        <span className="ui-activity-headline" aria-live={running ? "polite" : undefined}>
          {headline(rows)}
        </span>
        {current && <Elapsed row={current} now={now} />}
        <IconChevronDown className="ui-activity-chevron" size={16} stroke={1.75} aria-hidden="true" />
      </button>
      <Collapse expanded={open} transitionDuration={160}>
        <ol className="ui-activity-list" id={panelId}>
          {rows.map((r) => (
            <li key={r.id} className="ui-activity-row" data-status={r.status}>
              <span className="ui-activity-icon" title={STATUS_WORD[r.status]}>
                <RowIcon status={r.status} />
              </span>
              <span className="ui-activity-label">{r.label}</span>
              {r.summary && <span className="ui-activity-summary">{r.summary}</span>}
              <Elapsed row={r} now={now} />
              {r.status !== "running" && !!r.steps?.length && <Steps steps={r.steps} status={r.status} />}
            </li>
          ))}
        </ol>
      </Collapse>
      {current?.draft && <DraftBox draft={current.draft} />}
      {current?.steps && <Steps steps={current.steps} status="running" />}
    </div>
  );
}
