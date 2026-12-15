import type * as api from "../api";
import { savingNote } from "../lib/savedVideos";
import { useCountUp } from "../lib/useCountUp";
import { StatusChip } from "./ui/StatusChip";

// A save running in the background: its stage, a bar and a percentage that count up between checks (so it climbs
// 1, 2, 3 ... instead of jumping), and what it is downloading. Shown from the click on Save (`starting`), as the
// request itself takes a moment. `block`: the bar takes the full width (a card) instead of a table cell's 120 px.
export function SavingProgress({
  title,
  progress,
  starting = false,
  block = false,
}: {
  title: string;
  progress: api.SaveProgress;
  starting?: boolean;
  block?: boolean;
}) {
  const percent = Math.min(100, Math.max(0, Math.floor(progress.percent)));
  const shown = useCountUp(percent);
  let note = savingNote(progress);
  if (starting) note = "Starting";
  else if (progress.stage === "done" && shown < 100) note = "Finishing up"; // "Saved" once the count reaches 100%
  return (
    <div className="ui-videos-save" data-block={block || undefined}>
      <StatusChip tone="info" label={progress.stage === "waiting" ? "Waiting to save" : `Saving · ${shown}%`} />
      <div
        className="ui-videos-progress"
        role="progressbar"
        aria-label={`Saving “${title}”`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        aria-valuetext={`${percent}%, ${note}`}
      >
        <div className="ui-videos-progress-fill" style={{ width: `${shown}%` }} />
      </div>
      <span className="ui-videos-save-meta">{note}</span>
    </div>
  );
}
