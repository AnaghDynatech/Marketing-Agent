// scripts/check-colors.mjs — fails when a colour is written anywhere in src/ other than src/tokens.css.
// Allowed: alpha colours inside box-shadow/drop-shadow, and lines marked with a `color-ok` comment + reason.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../src/', import.meta.url));
const HEX = /#[0-9a-fA-F]{8}\b|#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3,4}\b/g;
const FUNCTION = /\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(/g;
const NAMED = /(?<![-\w.#'"/])(?:white|black|red|green|blue|gray|grey|orange|yellow|purple|pink|navy|teal)(?![-\w(])/g;

const files = [];
(function walk(dir) { for (const n of readdirSync(dir)) { const p = join(dir, n);
  if (statSync(p).isDirectory()) walk(p); else if (/\.(css|tsx?)$/.test(n) && n !== 'tokens.css') files.push(p); } })(root);

const problems = [];
for (const file of files) {
  const isCss = file.endsWith('.css'); let inBlock = false;
  readFileSync(file, 'utf8').split('\n').forEach((line, i) => {
    if (line.includes('color-ok')) return;
    let t = line;
    if (inBlock) { const e = t.indexOf('*/'); if (e === -1) return; t = t.slice(e + 2); inBlock = false; }
    t = t.replace(/\/\*.*?\*\//g, '');
    if (t.includes('/*')) { t = t.slice(0, t.indexOf('/*')); inBlock = true; }
    t = t.replace(/\/\/.*$/, '');
    const shadowAt = (at) => { const s = Math.max(t.lastIndexOf(';', at), t.lastIndexOf('{', at)) + 1;
      const ends = [t.indexOf(';', at), t.indexOf('}', at)].filter((x) => x !== -1);
      return /(?:box-shadow|text-shadow|drop-shadow)/.test(t.slice(s, ends.length ? Math.min(...ends) : t.length)); };
    for (const m of t.matchAll(HEX)) {
      if (shadowAt(m.index) && (m[0].length === 9 || m[0].length === 5)) continue;
      if (isCss && !/[:,\s(]/.test(t[m.index - 1] ?? ' ')) continue;      // #id selectors
      if (!isCss && !/['"`(\s:=]/.test(t[m.index - 1] ?? ' ')) continue;  // #fragment links
      problems.push([file, i + 1, m[0]]);
    }
    for (const m of t.matchAll(FUNCTION)) if (!shadowAt(m.index)) problems.push([file, i + 1, m[0] + '…)']);
    if (isCss) for (const m of t.matchAll(NAMED)) { const b = t.slice(0, m.index);
      if (/[:,(]\s*$/.test(b) || (/\s$/.test(b) && /:[^;{}]*$/.test(b))) problems.push([file, i + 1, m[0]]); }
  });
}
if (problems.length) {
  console.error(`Colours written outside src/tokens.css (${problems.length}):`);
  for (const [f, l, w] of problems) console.error(`  ${relative(root, f).split(sep).join('/')}:${l}  ${w}`);
  console.error('\nUse a semantic token from src/tokens.css, or add one there. Mark a deliberate exception with "color-ok" and a reason.');
  process.exit(1);
}
console.log(`check:colors  ${files.length} files, no stray colours.`);
