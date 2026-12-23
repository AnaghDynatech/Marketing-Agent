// A paragraph of a post the person points at in the work panel's Post tab ("Ask about this"). It goes in the message
// box as a chip, and the message starts with it as a quote the Assistant reads (backend/agent/prompts/system.md):
//
//   > Post 63 · version 3 · paragraph 3
//   > It mirrors external catalog metadata into OneLake…
//
//   make it easier to understand
//
// Paragraphs are counted as the backend counts them (content_agent/validation.py paragraphs): the blocks between
// blank lines, the first line (the hook) being 1.

export interface ParagraphQuote {
  postId: number;
  version: number;
  paragraph: number;
  text: string;
}

const HEAD_RE = /^> Post (\d+) · version (\d+) · paragraph (\d+)\n/;

/** The blocks of a caption between blank lines, as the backend numbers them. */
export function captionParagraphs(caption: string): string[] {
  return caption
    .split(/\n\s*\n/)
    .map((p) => p.trim())
    .filter(Boolean);
}

/** The quote that starts a message about one paragraph. */
export function quoteBlock(q: ParagraphQuote): string {
  const lines = q.text.split("\n").map((line) => `> ${line}`.trimEnd());
  return `> Post ${q.postId} · version ${q.version} · paragraph ${q.paragraph}\n${lines.join("\n")}\n\n`;
}

/** A message that starts with such a quote: the quote and what the person wrote after it. */
export function parseQuote(text: string): (ParagraphQuote & { rest: string }) | null {
  const head = HEAD_RE.exec(text);
  if (!head) return null;
  const lines = text.slice(head[0].length).split("\n");
  const quoted: string[] = [];
  while (lines.length && lines[0].startsWith(">")) quoted.push(lines.shift()!.replace(/^> ?/, ""));
  if (!quoted.length) return null;
  return {
    postId: Number(head[1]),
    version: Number(head[2]),
    paragraph: Number(head[3]),
    text: quoted.join("\n"),
    rest: lines.join("\n").trim(),
  };
}
