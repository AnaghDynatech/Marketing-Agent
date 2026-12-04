import { useEffect, useRef } from "react";
import { IconSearch } from "@tabler/icons-react";

// 32px search pill. Filtering is the caller's job (controlled).
export function SearchField({
  value,
  onChange,
  placeholder = "Search",
  label,
  shortcut,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  /** Accessible name; defaults to the placeholder. */
  label?: string;
  /** A single key (e.g. "/") that focuses the field from anywhere outside a text field; shown as a key hint. */
  shortcut?: string;
}) {
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!shortcut) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key !== shortcut || e.ctrlKey || e.metaKey || e.altKey) return;
      const target = e.target as HTMLElement | null;
      if (target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))) return;
      e.preventDefault();
      inputRef.current?.focus();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [shortcut]);

  return (
    <span className="ui-search" role="search" data-has-shortcut={shortcut ? true : undefined}>
      <IconSearch className="ui-search-icon" size={16} stroke={1.75} aria-hidden="true" />
      <input
        ref={inputRef}
        className="ui-search-input"
        type="search"
        value={value}
        placeholder={placeholder}
        aria-label={label ?? placeholder}
        aria-keyshortcuts={shortcut}
        onChange={(e) => onChange(e.currentTarget.value)}
      />
      {shortcut && !value && (
        <kbd className="ui-search-kbd" aria-hidden="true">
          {shortcut}
        </kbd>
      )}
    </span>
  );
}
