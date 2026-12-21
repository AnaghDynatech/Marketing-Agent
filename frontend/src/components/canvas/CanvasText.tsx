import { useLayoutEffect, useRef, type CSSProperties, type ReactNode } from "react";
import type { ImageLayer } from "../../api";

type Dims = { width: number; height: number } | null;

// The server's text sizes (backend/visual_agent/styled_text.py, render_styled_text): never below _MIN_SIZE or above
// 200 px; a text without a size of its own starts at its box's height, at most 96 px.
const MIN_PX = 10;
const MAX_PX = 200;
const NO_SIZE_MAX_PX = 96;
// Inter's optical size for a text drawn at `px` pixels (compositor._OPTICAL_SIZE_PER_PIXEL, within the font's 14 to
// 32): the browser would otherwise pick it from the preview's smaller size, and wrap differently.
const OPTICAL_SIZE_PER_PIXEL = 0.5;
// The canvas font (canvas.css), asked for once more when it has not arrived yet, to fit the text again then.
const FONT_PROBE = '16px "Inter Canvas"';

// The styles whose paragraphs start with bold "Lead:" words (server: a style with a marker or `lead`), and the
// server's pattern for those words.
const LEAD_STYLES = new Set(["points", "bullets", "benefit"]);
const LEAD = /^(.{2,60}?:)\s+(\S.*)$/;

/** Python's round(), as the server rounds sizes: a half goes to the even number. */
function pyRound(value: number): number {
  const floor = Math.floor(value);
  const rest = value - floor;
  if (rest !== 0.5) return Math.round(value);
  return floor % 2 === 0 ? floor : floor + 1;
}

function opticalSize(px: number): number {
  return Math.min(Math.max(px * OPTICAL_SIZE_PER_PIXEL, 14), 32);
}

// The height of Inter's capitals and the depth of its descenders (g, j, p, q, y) at each size from MIN_PX to MAX_PX,
// as the server measures them (compositor._cap_height and _descent): font hinting rounds them to whole pixels in
// uneven steps. Each table is its value at MIN_PX, then one digit per size for how much it grows; printed by
// backend/scripts/canvas_font_metrics.py.
function metricTable(first: number, steps: string): number[] {
  const values = [first];
  for (const step of steps) values.push(values[values.length - 1] + Number(step));
  return values;
}
const CAPS = metricTable(8, "0102011010201012010102010201010201201011101110102001020102101020102010102010120102010102010111102010102010201010210102010201010201012010201010201020110201010201020101021010201020101020101201");
const DESCENTS = metricTable(2, "0100001000001001000001000001000100001000100000100001000100001010000010001000010001000001000100001000100000100010000100010000010001000010001000001000100001000100000100010000100010000010001000");

function capHeight(px: number): number {
  return CAPS[Math.min(Math.max(px, MIN_PX), MAX_PX) - MIN_PX];
}
function descent(px: number): number {
  return DESCENTS[Math.min(Math.max(px, MIN_PX), MAX_PX) - MIN_PX];
}

/** The size the server starts drawing a text at, in the image's pixels. */
function startPx(layer: ImageLayer, dims: NonNullable<Dims>): number {
  const own = pyRound((layer.size ?? 0) * dims.height);
  const px = own || Math.min(NO_SIZE_MAX_PX, Math.max(1, Math.floor(layer.height * dims.height)));
  return Math.max(MIN_PX, Math.min(px, MAX_PX));
}

/**
 * How the browser wrapped the text: the number of lines in each paragraph, and its widest line (with the indent
 * before it) in screen pixels. Only the letters count, not the paragraphs' boxes, which hold their leading too.
 */
function wrapped(el: HTMLElement): { lines: number[]; widest: number } {
  const left = el.getBoundingClientRect().left;
  const lines: number[] = [];
  let widest = 0;
  for (const para of Array.from(el.querySelectorAll<HTMLElement>(".ui-cv-para"))) {
    const rects: DOMRect[] = [];
    const walker = document.createTreeWalker(para, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const range = document.createRange();
      range.selectNodeContents(node);
      rects.push(...Array.from(range.getClientRects()).filter((rect) => rect.width > 0));
    }
    rects.sort((a, b) => a.bottom - b.bottom);
    // Pieces of one line share its baseline; the next line sits a whole line lower.
    const sameLine = parseFloat(getComputedStyle(para).fontSize) * 0.25;
    let count = 0;
    let bottom = -Infinity;
    let start = 0;
    let end = 0;
    for (const rect of rects) {
      if (rect.bottom - bottom > sameLine) {
        if (count) widest = Math.max(widest, end - start);
        count += 1;
        bottom = rect.bottom;
        start = Math.min(left, rect.left);
        end = rect.right;
      } else {
        start = Math.min(start, rect.left);
        end = Math.max(end, rect.right);
      }
    }
    if (count) widest = Math.max(widest, end - start);
    lines.push(count);
  }
  return { lines, widest };
}

/**
 * The text's height as the server measures it (styled_text._layout): from the first line's capitals to the last
 * line's descenders, each line a `leading` of its own size below the one before, a paragraph after the first `gap`
 * times the size further down and, in some styles, smaller (`rest`).
 */
function serverHeight(lines: number[], px: number, leading: number, gap: number, rest: number): number {
  let baseline: number | null = null;
  let last = px;
  for (let i = 0; i < lines.length; i += 1) {
    const size = i === 0 ? px : Math.max(MIN_PX, pyRound(px * rest));
    for (let line = 0; line < lines[i]; line += 1) {
      baseline = baseline === null ? capHeight(size) : baseline + size * leading + (line === 0 ? gap * px : 0);
    }
    if (lines[i]) last = size;
  }
  return baseline === null ? 0 : baseline + descent(last);
}

function cssNumber(css: CSSStyleDeclaration, name: string, fallback: number): number {
  const value = parseFloat(css.getPropertyValue(name));
  return Number.isFinite(value) ? value : fallback;
}

/**
 * Draws the text smaller when it does not fit its box, as the server does (render_styled_text): from its own size
 * down 1 px at a time until it is no taller than the box (1 px to spare) and no line is wider, never below 10 px.
 * The size goes on the element as --layer-fit-px (and its optical size as --layer-fit-opsz); at its own size, they
 * are taken off again.
 */
function fitText(el: HTMLElement, start: number, box: { width: number; height: number }, scale: number) {
  const css = getComputedStyle(el);
  const leading = cssNumber(css, "--cv-lh", 1.4);
  const gap = cssNumber(css, "--cv-gap", 0);
  const rest = cssNumber(css, "--cv-rest", 1);
  let px = start;
  for (;;) {
    el.style.setProperty("--layer-fit-px", String(px));
    el.style.setProperty("--layer-fit-opsz", String(opticalSize(px)));
    const { lines, widest } = wrapped(el);
    const fits = serverHeight(lines, px, leading, gap, rest) <= box.height + 1 && widest <= (box.width + 1) * scale;
    if (fits || px <= MIN_PX) break;
    px -= 1;
  }
  if (px === start) {
    el.style.removeProperty("--layer-fit-px");
    el.style.removeProperty("--layer-fit-opsz");
  }
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function highlighted(text: string, phrases: RegExp | null, key: string): ReactNode {
  if (!phrases) return text;
  return text.split(phrases).map((part, i) =>
    i % 2 === 1 ? (
      <span key={`${key}${i}`} className="ui-cv-layer-accent">
        {part}
      </span>
    ) : (
      part
    ),
  );
}

// A styled text's words as the server draws them (visual_agent/styled_text.py): one block per paragraph (a line of
// the text), so the CSS can give the first its own weight and colour, the rest their size and the gap before each;
// a bullet's or a Section 2 item's "Label:" bold; and the phrases in `highlight` (the product a one-pager's Title
// names) in the accent colour.
function layerText(layer: ImageLayer): ReactNode {
  const text = layer.text ?? "";
  if (!layer.style) return text;
  const words = (layer.highlight ?? []).filter((phrase) => phrase.trim());
  const phrases = words.length ? new RegExp(`(${words.map(escapeRegExp).join("|")})`, "i") : null;
  const paragraphs = text
    .split("\n")
    .map((para) => para.trim())
    .filter(Boolean);
  return paragraphs.map((para, i) => {
    const lead = LEAD_STYLES.has(layer.style ?? "") ? LEAD.exec(para) : null;
    return (
      <span key={i} className="ui-cv-para">
        {lead ? (
          <>
            <span className="ui-cv-lead">{highlighted(lead[1], phrases, "l")}</span>{" "}
            {highlighted(lead[2], phrases, "b")}
          </>
        ) : (
          highlighted(para, phrases, "p")
        )}
      </span>
    );
  });
}

// A styled text layer: its colours, its size in the image's pixels (--layer-unit is one of them on screen) and its
// optical size - runtime data, like the layer's position.
function textStyle(layer: ImageLayer, dims: Dims): CSSProperties | undefined {
  if (!layer.style) return undefined;
  const style: Record<string, string> = {};
  if (layer.color) style["--layer-color"] = layer.color;
  if (layer.accent) style["--layer-accent"] = layer.accent;
  if (dims) {
    const px = startPx(layer, dims);
    style["--layer-unit"] = `${100 / dims.width}cqw`;
    style["--layer-opsz"] = String(opticalSize(px));
    style.fontSize = `calc(var(--layer-fit-px, ${px}) * var(--layer-unit))`;
  }
  return style as CSSProperties;
}

/**
 * A text layer in the canvas window. A styled text (a post design's or a one-pager's) is laid out as the server lays
 * it out, and drawn smaller when its box is too small for it, as the saved image will be.
 */
export function CanvasText({ layer, dims, zoom }: { layer: ImageLayer; dims: Dims; zoom: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const start = dims && layer.style ? startPx(layer, dims) : null;
  const highlight = (layer.highlight ?? []).join("\n");

  // Fitted again whenever the text, its box or the zoom changes, and once more when the canvas font arrives.
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || !dims || start === null || layer.width <= 0) return;
    const box = {
      width: Math.max(1, Math.floor(layer.width * dims.width)),
      height: Math.max(1, Math.floor(layer.height * dims.height)),
    };
    const fit = () => fitText(el, start, box, el.getBoundingClientRect().width / (layer.width * dims.width));
    fit();
    if (document.fonts.check(FONT_PROBE)) return;
    let live = true;
    document.fonts.load(FONT_PROBE).then(
      () => {
        if (live) fit();
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [dims, start, zoom, layer.width, layer.height, layer.text, layer.style, highlight]);

  return (
    <div ref={ref} className="ui-cv-layer-text" data-style={layer.style ?? undefined} style={textStyle(layer, dims)}>
      {layerText(layer)}
    </div>
  );
}
