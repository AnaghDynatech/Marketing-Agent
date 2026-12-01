// UI audit screenshot harness (Playwright). Not part of the app bundle,
// not run in CI, not wired into build/lint. Run manually:
//
//   UI_AUDIT_EMAIL=... UI_AUDIT_PASSWORD=... node scripts/ui-audit-screenshot.mjs <before|after>
//
// Requires the frontend dev server already running locally (npm run dev)
// and reachable at UI_AUDIT_BASE_URL (default http://localhost:5173).
// Credentials are read from env only - never logged, printed or written
// to disk anywhere in this script.
import { chromium } from 'playwright';
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';

const EMAIL = process.env.UI_AUDIT_EMAIL;
const PASSWORD = process.env.UI_AUDIT_PASSWORD;
const BASE_URL = process.env.UI_AUDIT_BASE_URL || 'http://localhost:5173';
const PHASE = process.argv[2] === 'after' ? 'after' : 'before';

if (!EMAIL || !PASSWORD) {
  console.error(
    'UI_AUDIT_EMAIL and/or UI_AUDIT_PASSWORD are not set. Stopping - set both ' +
      'env vars (a throwaway test account) before running this script.',
  );
  process.exit(1);
}

const OUT_DIR = join(import.meta.dirname, '..', 'docs', 'ui-audit', PHASE);
mkdirSync(OUT_DIR, { recursive: true });

const VIEWPORTS = [
  { label: 'desktop', width: 1440, height: 900 },
  { label: 'mobile', width: 390, height: 844 },
];

const SCHEMES = ['light', 'dark'];

// route -> [path, friendly name]; canvas-edit needs a real post version's
// image query params to render anything meaningful, so it's skipped here
// and should be screenshotted manually if needed.
const SCREENS = [
  ['/', 'dashboard'],
  ['/topics', 'topics'],
  ['/content', 'content'],
  ['/approved', 'approved'],
  ['/assets', 'assets'],
  ['/sources', 'sources'],
];

async function login(page) {
  await page.goto(`${BASE_URL}/login`, { waitUntil: 'networkidle' });
  // Mantine's `required` prop appends a visible "*" to the label text
  // (e.g. "Email *"), so match the prefix rather than the exact string.
  await page.getByLabel(/^Email/).fill(EMAIL);
  await page.getByLabel(/^Password/).fill(PASSWORD);
  await page.getByRole('button', { name: /sign in|log in/i }).click();
  await page.waitForURL((url) => url.pathname !== '/login', { timeout: 15000 });
}

async function setScheme(page, scheme) {
  await page.evaluate((s) => {
    document.documentElement.setAttribute('data-mantine-color-scheme', s);
    try {
      localStorage.setItem('mantine-color-scheme-value', s);
    } catch {
      /* ignore - private mode etc. */
    }
  }, scheme);
}

async function run() {
  const browser = await chromium.launch();
  try {
    for (const viewport of VIEWPORTS) {
      const context = await browser.newContext({
        viewport: { width: viewport.width, height: viewport.height },
      });
      const page = await context.newPage();
      await login(page);

      for (const scheme of SCHEMES) {
        await setScheme(page, scheme);
        for (const [path, name] of SCREENS) {
          await page.goto(`${BASE_URL}${path}`, { waitUntil: 'networkidle' });
          await page.waitForTimeout(300); // let skeleton->content settle
          const file = join(OUT_DIR, `${name}-${viewport.label}-${scheme}.png`);
          await page.screenshot({ path: file, fullPage: true });
          console.log(`saved ${file}`);
        }
      }
      await context.close();
    }
  } finally {
    await browser.close();
  }
}

run().catch((err) => {
  console.error('Screenshot run failed:', err.message);
  process.exit(1);
});
