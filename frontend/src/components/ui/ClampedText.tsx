import { useId, useLayoutEffect, useRef, useState } from "react";

// Long text cut to a few lines, with Show more / Show less when (and only when) it is actually cut.
// Line breaks in the text are kept. Empty text shows `empty` in a muted style, so "none" never looks like a blank.
export function ClampedText({ text, empty = "None" }: { text: string | null | undefined; empty?: string }) {
  const [open, setOpen] = useState(false);
  const [cut, setCut] = useState(false);
  const ref = useRef<HTMLParagraphElement>(null);
  const id = useId();
  const value = (text ?? "").trim();

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || open) return;
    const measure = () => setCut(el.scrollHeight > el.clientHeight + 1);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [value, open]);

  if (!value) return <span className="ui-clamped-empty">{empty}</span>;
  return (
    <div className="ui-clamped">
      <p className="ui-clamped-text" id={id} ref={ref} data-open={open || undefined}>
        {value}
      </p>
      {(cut || open) && (
        <button
          type="button"
          className="ui-clamped-toggle"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => setOpen((v) => !v)}
        >
          {open ? "Show less" : "Show more"}
        </button>
      )}
    </div>
  );
}
