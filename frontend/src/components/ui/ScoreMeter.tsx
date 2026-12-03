import type { CSSProperties } from "react";

// Topic score (data, not status): tabular number + 48x6 track filled in --series-score.
export function ScoreMeter({ score }: { score: number | null | undefined }) {
  const value = Math.max(0, Math.min(100, Math.round(Number(score) || 0)));
  return (
    <span className="ui-score" role="img" aria-label={`Score ${value} of 100`}>
      <span className="ui-score-value" aria-hidden="true">
        {value}
      </span>
      <span className="ui-score-track" aria-hidden="true">
        <span className="ui-score-fill" style={{ "--score": `${value}%` } as CSSProperties} />
      </span>
    </span>
  );
}
