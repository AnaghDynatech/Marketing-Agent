// The browser's own copies of what the app reads (used by request() in api.ts). A page opened again shows its copy at
// once while the server is asked for the newest answer. Copies live in this tab's memory only: a page reload, closing
// the tab or signing out removes them.
//
// Only the paths listed here are kept. Everything else (chats, sign-in, notifications, what waits for approval in a chat,
// LinkedIn, links to saved videos) is always read from the server and never kept.

const SECOND = 1000;
const MINUTE = 60 * SECOND;

/** How long a copy answers by itself, without asking the server. 0: the server is always asked, the copy is only what
 * the page shows until it answers. */
const KEPT: { path: RegExp; reuseMs: number }[] = [
  { path: /^\/(content|assets)\/config$/, reuseMs: 5 * MINUTE },
  { path: /^\/topics\/\d+\/sources$/, reuseMs: 5 * MINUTE }, // written once, when the topic is made
  { path: /^\/content\/posts\?/, reuseMs: 5 * SECOND },
  { path: /^\/topics\?/, reuseMs: 5 * SECOND },
  { path: /^\/sources\?/, reuseMs: 5 * SECOND },
  { path: /^\/assets$/, reuseMs: 5 * SECOND },
  { path: /^\/content\/rules$/, reuseMs: 5 * SECOND },
  { path: /^\/content\/posts\/\d+$/, reuseMs: 0 },
  { path: /^\/content\/(selected|approval-requests)(\?|$)/, reuseMs: 0 },
  { path: /^\/topics\/own\?/, reuseMs: 0 },
  { path: /^\/topics\/(\d+|selected)$/, reuseMs: 0 },
  { path: /^\/research\/topics\?/, reuseMs: 0 },
  { path: /^\/videos(\/(saved|approved|reviews))?\?/, reuseMs: 0 },
  { path: /^\/assistant\/notes(\?|$)/, reuseMs: 0 }, // the notebook, shared by everyone; the chats are not kept
  { path: /^\/admin\/(users$|activity\?|assistant\/(usage|runs)\?)/, reuseMs: 0 },
];

// Changes that leave every kept answer as it was: chats (the Assistant page drops the copies itself when an agent
// changed something), notifications, and sign-in (AuthContext drops them). A change to the notebook is a change.
const NOT_A_CHANGE = /^\/(assistant(?!\/notes)|notifications|auth)(\/|\?|$)/;

const MAX_COPIES = 60;
const MAX_AGE_MS = 30 * MINUTE;

/** A kept answer and when the server gave it. */
export type Copy<T> = { data: T; at: Date };

const copies = new Map<string, { data: unknown; at: number; reuse: boolean }>();
const running = new Map<string, Promise<unknown>>(); // reads on their way, shared by whoever asks for the same thing
let changes = 0; // how many times something changed; a read that began before a change must not be kept
let session = 0; // goes up when the person signs in or out

const reuseMsOf = (path: string) => KEPT.find((k) => k.path.test(path))?.reuseMs;

function drop() {
  copies.clear();
  running.clear();
}

/** Something was changed on the server: every copy may be out of date. */
export function dropCopies() {
  changes += 1;
  drop();
}

/** Someone signed in or out: nothing kept for one person is shown to another. */
export function forgetEverything() {
  session += 1;
  drop();
}

/** The person pressed Refresh: the next reads really ask the server. The copies stay for what the pages show. */
export function askServerNext() {
  for (const copy of copies.values()) copy.reuse = false;
  running.clear();
}

/** The kept answer for a path, for a page to show while it asks the server; null when there is none. */
export function peek<T>(path: string): Copy<T> | null {
  const copy = copies.get(path);
  if (!copy || Date.now() - copy.at > MAX_AGE_MS) return null;
  return { data: structuredClone(copy.data) as T, at: new Date(copy.at) };
}

function keep(path: string, data: unknown) {
  copies.delete(path); // added again at the end: the oldest copy is the first
  copies.set(path, { data: structuredClone(data), at: Date.now(), reuse: true });
  for (const oldest of copies.keys()) {
    if (copies.size <= MAX_COPIES) break;
    copies.delete(oldest);
  }
}

async function readAndKeep<T>(path: string, read: () => Promise<T>): Promise<T> {
  for (let again = false; ; again = true) {
    const before = { changes, session };
    const data = await read().catch((err: unknown) => {
      const status = (err as { status?: number } | null)?.status;
      if (status === 404 || status === 403) copies.delete(path); // gone, or no longer theirs to see: not shown again
      throw err;
    });
    if (session !== before.session) return data;
    if (changes === before.changes) {
      keep(path, data);
      return data;
    }
    // Something changed while this was read: the answer may be from before it. Ask once more, never in circles.
    if (again) return data;
  }
}

/** A read (GET): from a copy only seconds old, from the same read already on its way, or from the server. */
export async function cachedRead<T>(path: string, read: () => Promise<T>): Promise<T> {
  const reuseMs = reuseMsOf(path);
  if (reuseMs === undefined) return read();
  const copy = copies.get(path);
  if (copy?.reuse && Date.now() - copy.at < reuseMs) return structuredClone(copy.data) as T;
  let current = running.get(path) as Promise<T> | undefined;
  if (!current) {
    const started = readAndKeep(path, read).finally(() => {
      if (running.get(path) === started) running.delete(path);
    });
    running.set(path, started);
    current = started;
  }
  return structuredClone(await current);
}

/** A change (POST, PUT, PATCH, DELETE): drops the copies when it ends, also when it failed (part of it may be done). */
export async function change<T>(path: string, send: () => Promise<T>): Promise<T> {
  if (NOT_A_CHANGE.test(path)) return send();
  try {
    return await send();
  } finally {
    dropCopies();
  }
}
