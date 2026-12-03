// Single-choice filter pills with count chips. A pill with a zero count is disabled
// (unless it is the selected one). Arrow keys move between pills.
import { useRef, type KeyboardEvent } from "react";

export interface FilterPill<T extends string> {
  value: T;
  label: string;
  count?: number;
}

export function FilterPills<T extends string>({
  options,
  value,
  onChange,
  label,
}: {
  options: FilterPill<T>[];
  value: T;
  onChange: (value: T) => void;
  label: string;
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const enabled = options
      .map((o, i) => ({ o, i }))
      .filter(({ o }) => o.count !== 0 || o.value === value);
    const at = enabled.findIndex(({ o }) => o.value === value);
    const next = enabled[(at + (e.key === "ArrowRight" ? 1 : enabled.length - 1)) % enabled.length];
    if (!next) return;
    e.preventDefault();
    onChange(next.o.value);
    refs.current[next.i]?.focus();
  }

  return (
    <div className="ui-filter-pills" role="radiogroup" aria-label={label} onKeyDown={onKeyDown}>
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
            tabIndex={selected ? 0 : -1}
            disabled={o.count === 0 && !selected}
            className="ui-filter-pill"
            data-selected={selected || undefined}
            onClick={() => onChange(o.value)}
          >
            {o.label}
            {o.count !== undefined && <span className="ui-filter-pill-count">{o.count}</span>}
          </button>
        );
      })}
    </div>
  );
}
