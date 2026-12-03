import { IconSearch } from "@tabler/icons-react";

// 32px search pill. Filtering is the caller's job (controlled).
export function SearchField({
  value,
  onChange,
  placeholder = "Search",
  label,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  /** Accessible name; defaults to the placeholder. */
  label?: string;
}) {
  return (
    <span className="ui-search" role="search">
      <IconSearch className="ui-search-icon" size={16} stroke={1.75} aria-hidden="true" />
      <input
        className="ui-search-input"
        type="search"
        value={value}
        placeholder={placeholder}
        aria-label={label ?? placeholder}
        onChange={(e) => onChange(e.currentTarget.value)}
      />
    </span>
  );
}
