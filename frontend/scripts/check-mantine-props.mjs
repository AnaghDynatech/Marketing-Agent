// scripts/check-mantine-props.mjs — keeps pages on the design system when using Mantine.
// Fails on, in src/ outside the allowed files below:
//   - Mantine colour props: color= / c= / bg= whose value isn't "var(--…)", "dimmed" or "inherit",
//     and any color={…} / c={…} / bg={…} expression (use StatusChip, notify or a token instead);
//   - colour keys in objects (color, background, backgroundColor, borderColor) with a literal value;
//   - size="xs" on <Button> or <ActionIcon> (main and secondary actions stay readable).
// Skip a line on purpose with a `mantine-ok` comment and a reason.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../src/', import.meta.url));
// Where Mantine is wired to the tokens; these may use colour props.
const ALLOW = ['components/ui/', 'theme.ts', 'lib/notify.ts'];
const OK_VALUES = new Set(['dimmed', 'inherit']);

const PROP_STRING = /(?<![\w-])(color|c|bg)=(["'])([^"']*)\2/g;
const PROP_EXPR = /(?<![\w-])(color|c|bg)=\{(?!\s*["'`]var\(--)/g;
const OBJ_KEY = /(?<![\w-])(color|background|backgroundColor|borderColor)\s*:\s*["'`](?!var\(--)/g;
const XS_ACTION = /<(Button|ActionIcon)(?=[\s/>])[^>]*?\bsize=["']xs["']/g;

const files = [];
(function walk(dir) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) walk(p);
    else if (/\.(tsx?)$/.test(n)) files.push(p);
  }
})(root);

const rel = (f) => relative(root, f).split(sep).join('/');
const problems = [];
for (const file of files) {
  const r = rel(file);
  if (ALLOW.some((a) => r === a || r.startsWith(a))) continue;
  const text = readFileSync(file, 'utf8');
  const lines = text.split('\n');
  const lineOf = (i) => text.slice(0, i).split('\n').length;
  const skip = (ln) => lines[ln - 1].includes('mantine-ok') || /^\s*(\/\/|\*)/.test(lines[ln - 1]);

  lines.forEach((line, i) => {
    const ln = i + 1;
    if (skip(ln)) return;
    for (const m of line.matchAll(PROP_STRING)) {
      const v = m[3].trim();
      if (!v.startsWith('var(--') && !OK_VALUES.has(v)) problems.push([r, ln, m[0]]);
    }
    for (const m of line.matchAll(PROP_EXPR)) problems.push([r, ln, `${m[1]}={…}`]);
    for (const m of line.matchAll(OBJ_KEY)) problems.push([r, ln, `${m[1]}: literal`]);
  });
  for (const m of text.matchAll(XS_ACTION)) {
    const ln = lineOf(m.index + m[0].length);
    if (!skip(ln)) problems.push([r, ln, `<${m[1]} size="xs">`]);
  }
}

if (problems.length) {
  console.error(`Mantine props that bypass the design system (${problems.length}):`);
  for (const [f, l, w] of problems) console.error(`  ${f}:${l}  ${w}`);
  console.error('\nUse a shared component from src/components/ui/, StatusChip, notify, or a var(--token).');
  console.error('Mark a deliberate exception with "mantine-ok" and a reason.');
  process.exit(1);
}
console.log(`check:mantine  ${files.length} files, no Mantine colour props or xs actions outside the allowed files.`);
