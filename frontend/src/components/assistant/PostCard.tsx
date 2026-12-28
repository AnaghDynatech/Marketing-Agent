import { Fragment, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@mantine/core";
import {
  IconArrowRight,
  IconBrandLinkedin,
  IconCalendarEvent,
  IconChevronDown,
  IconDots,
  IconExternalLink,
  IconFileText,
  IconLinkOff,
  IconPhoto,
  type Icon,
} from "@tabler/icons-react";
import type { AssistantPostCard, AssistantPostChange } from "../../api";
import { StatusChip } from "../ui/StatusChip";

const TILE_ICON: Partial<Record<AssistantPostCard["action"], Icon>> = {
  image: IconPhoto,
  posted: IconBrandLinkedin,
  scheduled: IconCalendarEvent,
  removed: IconLinkOff,
};

function what(card: AssistantPostCard): string {
  if (card.action === "made") return `Made post ${card.post_id}`;
  if (card.action === "submitted") return `Sent version ${card.version_number} of post ${card.post_id} for review`;
  if (card.action === "posted") return `Posted post ${card.post_id} on LinkedIn`;
  if (card.action === "scheduled") return `Scheduled post ${card.post_id}`;
  if (card.action === "removed") return `Removed post ${card.post_id} from LinkedIn`;
  if (card.action === "hashtags") return `Changed the hashtags of version ${card.version_number} of post ${card.post_id}`;
  if (card.action === "image") return `Made the image of version ${card.version_number} of post ${card.post_id}`;
  if (card.action === "edited") return `Changed version ${card.version_number} of post ${card.post_id}`;
  return `Made version ${card.version_number} of post ${card.post_id}`;
}

// ---------------------------------------------------------------------------
// The before and after of an edit, as Claude Code shows its edits: what was taken out in red with a "−", what was put
// in in green with a "+", and the paragraphs left as they were only counted.

type Piece = { text: string; changed: boolean };

// Past this height the change folds, with "Show the whole change" (a whole caption rewritten is long).
const FOLDED_PX = 232;
// Words are marked inside a paragraph only when at least this share of them stayed: a small rewrite. When most of it
// is new, marking words would only add noise.
const MARK_WORDS_FROM = 0.5;

/** The words of a paragraph, each with the space after it, so it can be put back together exactly. */
function words(text: string): string[] {
  return text.match(/\S+\s*/g) ?? [];
}

/** Which words of a paragraph were taken out and which put in (the longest run they share stays unmarked), or null
 * when most of the paragraph is new. */
function wordChanges(before: string, after: string): { before: Piece[]; after: Piece[] } | null {
  const a = words(before);
  const b = words(after);
  if (!a.length || !b.length || a.length * b.length > 60_000) return null;
  const same = (x: string, y: string) => x.trim() === y.trim();
  const n = a.length;
  const m = b.length;
  // table[i][j]: how many words a[i..] and b[j..] share, in order.
  const table = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      table[i][j] = same(a[i], b[j]) ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1]);
    }
  }
  const left: Piece[] = [];
  const right: Piece[] = [];
  const add = (into: Piece[], text: string, changed: boolean) => {
    const last = into[into.length - 1];
    if (last && last.changed === changed) last.text += text;
    else into.push({ text, changed });
  };
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (same(a[i], b[j])) {
      add(left, a[i++], false);
      add(right, b[j++], false);
    } else if (table[i + 1][j] >= table[i][j + 1]) add(left, a[i++], true);
    else add(right, b[j++], true);
  }
  while (i < n) add(left, a[i++], true);
  while (j < m) add(right, b[j++], true);
  return table[0][0] / Math.max(n, m) >= MARK_WORDS_FROM ? { before: left, after: right } : null;
}

function Marked({ pieces }: { pieces: Piece[] }) {
  return pieces.map((p, i) => {
    if (!p.changed) return <Fragment key={i}>{p.text}</Fragment>;
    const [, word, space] = /^([\s\S]*?)(\s*)$/.exec(p.text) ?? [p.text, p.text, ""];
    return (
      <Fragment key={i}>
        <mark className="ui-change-mark">{word}</mark>
        {space}
      </Fragment>
    );
  });
}

function ChangeLine({ kind, text, pieces }: { kind: "removed" | "added"; text: string; pieces: Piece[] | null }) {
  return (
    <div className="ui-change-line" data-kind={kind}>
      <span className="ui-change-sign" aria-hidden="true">
        {kind === "removed" ? "−" : "+"}
      </span>
      <p className="ui-change-text">
        <span className="sr-only">{kind === "removed" ? "Taken out: " : "Put in: "}</span>
        {pieces ? <Marked pieces={pieces} /> : text}
      </p>
    </div>
  );
}

type Row = { kind: "same"; count: number } | { kind: "removed" | "added"; text: string; pieces: Piece[] | null };

/** The change as rows; a paragraph taken out and the one put in its place get their changed words marked. */
function changeRows(change: AssistantPostChange): Row[] {
  const rows: Row[] = [];
  const parts = change.parts;
  let k = 0;
  while (k < parts.length) {
    const part = parts[k];
    if (part.kind === "same") {
      rows.push({ kind: "same", count: part.count });
      k += 1;
      continue;
    }
    const removed: string[] = [];
    const added: string[] = [];
    // A run of paragraphs taken out, then the ones put in their place.
    for (let p = parts[k]; p && p.kind === "removed"; p = parts[++k]) removed.push(p.text);
    for (let p = parts[k]; p && p.kind === "added"; p = parts[++k]) added.push(p.text);
    const paired = removed.length === added.length ? removed.map((r, i) => wordChanges(r, added[i])) : [];
    removed.forEach((text, i) => rows.push({ kind: "removed", text, pieces: paired[i]?.before ?? null }));
    added.forEach((text, i) => rows.push({ kind: "added", text, pieces: paired[i]?.after ?? null }));
  }
  return rows;
}

export function ChangeView({ change }: { change: AssistantPostChange }) {
  const [open, setOpen] = useState(false);
  const [tall, setTall] = useState(false);
  const body = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = body.current;
    if (!el) return;
    const observer = new ResizeObserver(() => setTall(el.scrollHeight > FOLDED_PX + 24));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const rows = changeRows(change);
  const tags = change.hashtags;
  const gone = tags ? tags.before.filter((t) => !tags.after.includes(t)) : [];
  const added = tags ? tags.after.filter((t) => !tags.before.includes(t)) : [];
  const title = change.paragraph !== null ? `What changed · paragraph ${change.paragraph}` : "What changed in the caption";
  const folded = tall && !open;
  return (
    <div className="ui-change" role="group" aria-label={title}>
      <p className="ui-change-title">{title}</p>
      <div className="ui-change-body" ref={body} data-folded={folded || undefined}>
        {rows.map((row, i) =>
          row.kind === "same" ? (
            <p key={i} className="ui-change-same">
              <IconDots size={14} stroke={1.75} aria-hidden="true" />
              {row.count} paragraph{row.count === 1 ? "" : "s"} unchanged
            </p>
          ) : (
            <ChangeLine key={i} kind={row.kind} text={row.text} pieces={row.pieces} />
          ),
        )}
        {(gone.length > 0 || added.length > 0) && (
          <p className="ui-change-tags">
            <span className="ui-change-tags-label">Hashtags</span>
            {gone.map((t) => (
              <span key={`-${t}`} className="ui-change-tag" data-kind="removed">
                <span className="sr-only">taken out </span>−{t}
              </span>
            ))}
            {added.map((t) => (
              <span key={`+${t}`} className="ui-change-tag" data-kind="added">
                <span className="sr-only">put in </span>+{t}
              </span>
            ))}
          </p>
        )}
      </div>
      {tall && (
        <button type="button" className="ui-change-more" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
          {open ? "Show less" : "Show the whole change"}
          <IconChevronDown size={14} stroke={1.75} aria-hidden="true" />
        </button>
      )}
    </div>
  );
}

// A post the Assistant made or changed: what it did, where the post is now, and the way to open it on the Content
// page (approvals and posting happen there). A change shows its before and after under it.
export function PostCards({ cards }: { cards: AssistantPostCard[] }) {
  return (
    <ul className="ui-post-cards" aria-label="Posts the Assistant made or changed">
      {cards.map((card, i) => {
        const TileIcon = TILE_ICON[card.action] ?? IconFileText;
        return (
          <li
            key={`${card.post_id}-${card.action}-${card.version_number ?? "all"}-${i}`}
            className="ui-post-card"
            data-change={card.change ? "" : undefined}
          >
            <span className="ui-tile" data-size="sm" aria-hidden="true">
              <TileIcon size={16} stroke={1.75} />
            </span>
            <div className="ui-post-card-text">
              <span className="ui-post-card-action">{what(card)}</span>
              <span className="ui-post-card-title" title={card.title}>
                {card.title}
              </span>
              <span className="ui-post-card-meta">
                <StatusChip kind="post" value={card.status} />
                <span>
                  {card.versions} version{card.versions === 1 ? "" : "s"}
                </span>
              </span>
            </div>
            {card.post_url ? (
              <Button
                component="a"
                href={card.post_url}
                target="_blank"
                rel="noreferrer"
                variant="default"
                size="compact-sm"
                rightSection={<IconExternalLink size={14} stroke={1.75} aria-hidden="true" />}
                aria-label={`View post ${card.post_id} on LinkedIn`}
              >
                View on LinkedIn
              </Button>
            ) : (
              <Button
                component={Link}
                to={`/content/posts/${card.post_id}`}
                variant="default"
                size="compact-sm"
                rightSection={<IconArrowRight size={14} stroke={1.75} aria-hidden="true" />}
                aria-label={`Open post ${card.post_id} in Content`}
              >
                Open in Content
              </Button>
            )}
            {card.change && <ChangeView change={card.change} />}
          </li>
        );
      })}
    </ul>
  );
}
