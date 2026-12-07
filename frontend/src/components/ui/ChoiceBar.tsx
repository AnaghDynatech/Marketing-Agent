import { useRef, type KeyboardEvent, type ReactNode } from "react";
import { IconCheck } from "@tabler/icons-react";

export interface ChoiceOption<T extends string> {
  value: T;
  label: ReactNode;
  /** Shown instead of the check mark when the option is not selected (e.g. a calendar). */
  icon?: ReactNode;
  /** Accessible name when `label` is not plain text. */
  ariaLabel?: string;
}

// One choice among a few. "joined" (default): outlined buttons side by side ("Any time | Today | 7 days").
// "pills": separate rounded pills that wrap (asset types, library filters). The selected one gets a
// soft blue tint and, unless `showCheck` is off, a check mark. Arrow keys move between options.
export function ChoiceBar<T extends string>({
  options,
  value,
  onChange,
  label,
  variant = "joined",
  showCheck = true,
}: {
  options: ChoiceOption<T>[];
  value: T;
  onChange: (value: T) => void;
  label: string;
  variant?: "joined" | "pills";
  showCheck?: boolean;
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const at = options.findIndex((o) => o.value === value);
    const next = (at + (e.key === "ArrowRight" ? 1 : options.length - 1)) % options.length;
    e.preventDefault();
    onChange(options[next].value);
    refs.current[next]?.focus();
  }

  return (
    <div className="ui-choice-bar" data-variant={variant} role="radiogroup" aria-label={label} onKeyDown={onKeyDown}>
      {options.map((o, i) => {
        const selected = o.value === value;
        return (
          <button
            key={o.value}
            ref={(el) => {
              refs.current[i] = el;
            }}
            type="button"
            role="radio"
            aria-checked={selected}
            aria-label={o.ariaLabel}
            tabIndex={selected || (!options.some((x) => x.value === value) && i === 0) ? 0 : -1}
            className="ui-choice"
            data-selected={selected || undefined}
            onClick={() => onChange(o.value)}
          >
            {selected && showCheck ? <IconCheck size={16} stroke={1.75} aria-hidden="true" /> : o.icon}
            {o.label}
          </button>
        );
      })}
    </div>
  );
}
