import { IconCheck, IconCircleX } from "@tabler/icons-react";
import type { DescriptionAssessment, DescriptionLevel } from "../api";
import { Notice } from "./ui/Notice";

const LEVEL_LABEL: Record<DescriptionLevel, string> = {
  vague: "Too vague",
  needs_work: "Needs work",
  good: "Good",
  strong: "Strong",
};
const LEVEL_FILLED: Record<DescriptionLevel, number> = { vague: 1, needs_work: 2, good: 3, strong: 4 };

// Live read-out of how well a brand asset's description will work for the agents: a 4-step meter,
// what is still missing, and a warning when it reads like another asset. `stale` dims it while a new
// check is running so the numbers never look current when they are not.
export function DescriptionStrength({
  assessment,
  stale,
  describedById,
}: {
  assessment: DescriptionAssessment;
  stale?: boolean;
  describedById?: string;
}) {
  const { level, score, checks, similar, duplicate_description } = assessment;
  const missing = checks.filter((c) => !c.passed && c.id !== "unique");
  const passed = checks.filter((c) => c.passed).length;
  const closest = similar[0];

  return (
    <div className="ui-strength" data-level={level} data-stale={stale || undefined} id={describedById}>
      <div className="ui-strength-head">
        <div
          className="ui-strength-bars"
          role="meter"
          aria-label="Description strength"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={score}
          aria-valuetext={`${LEVEL_LABEL[level]}, ${score} out of 100`}
        >
          {[1, 2, 3, 4].map((step) => (
            <span key={step} data-on={step <= LEVEL_FILLED[level] || undefined} />
          ))}
        </div>
        <span className="ui-strength-label" aria-live="polite">
          {LEVEL_LABEL[level]}
        </span>
        <span className="ui-strength-count">
          {passed} of {checks.length} checks
        </span>
      </div>

      {missing.length > 0 ? (
        <ul className="ui-strength-list">
          {missing.slice(0, 3).map((c) => (
            <li key={c.id}>
              <IconCircleX size={16} stroke={1.75} aria-hidden="true" />
              {c.hint}
            </li>
          ))}
        </ul>
      ) : (
        <p className="ui-strength-ok">
          <IconCheck size={16} stroke={1.75} aria-hidden="true" />
          Clear, specific and different from your other assets.
        </p>
      )}

      {closest && (
        <Notice tone={duplicate_description ? "error" : "warning"}>
          {duplicate_description ? (
            <>
              Almost the same as <strong>{closest.name}</strong>: “{closest.description}” Say what makes this asset
              different, or the agent may pick the wrong one.
            </>
          ) : (
            <>
              Reads a lot like <strong>{closest.name}</strong>: “{closest.description}” Add what sets this one apart.
            </>
          )}
        </Notice>
      )}
    </div>
  );
}
