import { Pagination } from "@mantine/core";

// "Showing 11–20 of 34 sources" on the left, numbered page buttons on the right. Hidden pagination
// when everything fits on one page. The caller slices its own list (`page` is 1-based).
export function PaginationBar({
  page,
  pageSize,
  total,
  noun,
  plural,
  onChange,
  inFooter,
}: {
  page: number;
  pageSize: number;
  total: number;
  /** Singular noun for the range text: "source" -> "34 sources". */
  noun: string;
  /** When adding an "s" is wrong: "reply" -> "replies". */
  plural?: string;
  onChange: (page: number) => void;
  /** Render just the two pieces, for a container that already lays them out (a TableCard footer). */
  inFooter?: boolean;
}) {
  if (total === 0) return null;
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const from = (page - 1) * pageSize + 1;
  const to = Math.min(total, page * pageSize);
  const content = (
    <>
      <span className="ui-pagination-range" aria-live="polite">
        Showing {from}–{to} of {total} {total === 1 ? noun : (plural ?? `${noun}s`)}
      </span>
      {pages > 1 && <Pagination total={pages} value={page} onChange={onChange} aria-label={`${noun} pages`} />}
    </>
  );
  return inFooter ? content : <div className="ui-pagination-bar">{content}</div>;
}
