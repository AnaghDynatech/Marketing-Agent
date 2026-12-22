import { useId, useState } from "react";
import { Collapse, Loader } from "@mantine/core";
import { IconAlertCircle, IconChevronDown, IconCircleCheck, IconCircleDashed } from "@tabler/icons-react";
import type { ActivityRow } from "./turns";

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

function headline(rows: ActivityRow[]): string {
  const running = rows.find((r) => r.status === "running");
  if (running) return `${running.label}…`;
  if (rows.length === 1) return rows[0].summary ? `${rows[0].label} · ${rows[0].summary}` : rows[0].label;
  const failed = rows.filter((r) => r.status === "error").length;
  return `Looked things up in ${rows.length} steps${failed ? ` (${failed} didn't work)` : ""}`;
}

// What the Assistant did between its words: one row per tool call ("Searching posts for “copilot”" · "Found 3
// posts"). Folded to one line; open it to see every step.
export function ActivityGroup({ rows }: { rows: ActivityRow[] }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const running = rows.some((r) => r.status === "running");
  const failed = rows.some((r) => r.status === "error");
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
            </li>
          ))}
        </ol>
      </Collapse>
    </div>
  );
}
