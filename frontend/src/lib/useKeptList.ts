import { useState, type Dispatch, type SetStateAction } from "react";
import type { Copy } from "./cache";

// A list with filters, as the page shows it: it starts with the browser's copy for these filters (null when there is
// none), and other filters show their own copy at once. With no copy, the list on screen stays until the page sets the
// server's answer. A reload with the same filters never brings the copy back: what is on screen is newer.
// `filters` must stay the same object while the filters are the same (useMemo).
export function useKeptList<F extends object, T>(
  filters: F,
  peek: (filters: F) => Copy<T> | null,
): [T | null, Dispatch<SetStateAction<T | null>>] {
  const [data, setData] = useState<T | null>(() => peek(filters)?.data ?? null);
  const [shownFor, setShownFor] = useState(filters);
  if (shownFor !== filters) {
    setShownFor(filters);
    const copy = peek(filters);
    if (copy) setData(copy.data);
  }
  return [data, setData];
}
