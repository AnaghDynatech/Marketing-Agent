// UI audit screenshot harness (Playwright). Not part of the app bundle,
// not run in CI, not wired into build/lint. Run manually:
//
//   UI_AUDIT_EMAIL=... UI_AUDIT_PASSWORD=... node scripts/ui-audit-screenshot.mjs <before|after>
//
// Requires the frontend dev server (npm run dev) and the backend already
// running locally; the frontend must be reachable at UI_AUDIT_BASE_URL
// (default http://localhost:5173). Use an Admin account so /approvals and
// /admin can be captured. Credentials are read from env only - never
// logged, printed or written to disk anywhere in this script.
//
// Captures every route at 1440px and 390px, light and dark:
//   /login (signed out), /, /topics, /content, /content/posts/:id (a real
//   post), /approvals, /approved, /assets, /sources, /admin, an unknown URL
//   (404 handling), and /canvas-edit opened with the same query params
//   EditVersionModal builds for a real version that has an image.
import { chromium } from 'playwright';
import { mkdirSync, readdirSync, rmSync } from 'node:fs';
import { join } from 'node:path';

const EMAIL = process.env.UI_AUDIT_EMAIL;
const PASSWORD = process.env.UI_AUDIT_PASSWORD;
const BASE_URL = process.env.UI_AUDIT_BASE_URL || 'http://localhost:5173';
const PHASE = process.argv[2] === 'after' ? 'after' : 'before';
const TOKEN_KEY = 'marketing_agent_token';

if (!EMAIL || !PASSWORD) {
  console.error(
    'UI_AUDIT_EMAIL and/or UI_AUDIT_PASSWORD are not set. Stopping - set both ' +
      'env vars (an Admin account) before running this script.',
  );
  process.exit(1);
}

const OUT_DIR = join(import.meta.dirname, '..', 'docs', 'ui-audit', PHASE);
mkdirSync(OUT_DIR, { recursive: true });
// Start from a clean folder so stale screenshots from an earlier run can't
// be mistaken for this run's output.
for (const f of readdirSync(OUT_DIR)) if (f.endsWith('.png')) rmSync(join(OUT_DIR, f));

const VIEWPORTS = [
  { label: 'desktop', width: 1440, height: 900 },
  { label: 'mobile', width: 390, height: 844 },
];

const SCHEMES = ['light', 'dark'];

// [path, friendly name]. Dynamic routes (post detail, canvas) are added at
// runtime once a real post has been found.
const SCREENS = [
  ['/', 'dashboard'],
  ['/topics', 'topics'],
  ['/content', 'content'],
  ['/approvals', 'approvals'],
  ['/approved', 'approved'],
  ['/assets', 'assets'],
  ['/sources', 'sources'],
  ['/admin', 'security-roles'],
  ['/this-page-does-not-exist', 'not-found'],
];

const warnings = [];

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

async function shoot(page, name, viewport, scheme) {
  const file = join(OUT_DIR, `${name}-${viewport.label}-${scheme}.png`);
  await page.screenshot({ path: file, fullPage: true });
  console.log(`saved ${file}`);
}

// The app polls (notifications 20 s, Approvals 15 s, ...), so "network
// idle" may never arrive: wait for load, give idle a bounded chance, settle.
async function visit(page, path) {
  await page.goto(`${BASE_URL}${path}`, { waitUntil: 'load' });
  await page.waitForLoadState('networkidle', { timeout: 10000 }).catch(() => {});
  // Slow endpoints (the post list takes ~16 s) leave skeletons up after
  // load; wait for them to clear so the shot shows real content.
  const loaded = await page
    .waitForFunction(
      () => !document.querySelector('.mantine-Skeleton-root[data-visible], [aria-busy="true"]'),
      null,
      { timeout: 45000 },
    )
    .then(() => true, () => false);
  if (!loaded) warnings.push(`${path.split('?')[0]}: still loading after 45 s - captured as is`);
  await page.waitForTimeout(600); // let content settle
}

let apiBase = null; // learned from the app's own API calls at sign-in

async function login(page) {
  const onResponse = (r) => {
    const u = new URL(r.url());
    if (['/auth/login', '/auth/me', '/notifications'].includes(u.pathname) && r.ok()) apiBase = u.origin;
  };
  page.on('response', onResponse);
  await visit(page, '/login');
  // Mantine's `required` prop appends a visible "*" to the label text
  // (e.g. "Email *"), so match the prefix rather than the exact string.
  await page.getByLabel(/^Email/).fill(EMAIL);
  await page.getByLabel(/^Password/).fill(PASSWORD);
  await page.getByRole('button', { name: /sign in|log in/i }).click();
  await page.waitForURL((url) => url.pathname !== '/login', { timeout: 60000 });
  await page.waitForLoadState('networkidle', { timeout: 10000 }).catch(() => {});
  page.off('response', onResponse);
}

// Finds a real post (and, if possible, a version with an image) through
// the same API the app uses, at the address the app itself called.
async function findDynamicScreens(page) {
  if (!apiBase) {
    warnings.push('Could not learn the API address from sign-in - post detail and canvas skipped.');
    return [];
  }
  const token0 = await page.evaluate((k) => localStorage.getItem(k), TOKEN_KEY);
  const auth = token0 ? { Authorization: `Bearer ${token0}` } : {};
  let posts;
  try {
    const r = await page.request.get(`${apiBase}/content/posts?industry=IT`, { headers: auth, timeout: 60000 });
    posts = r.ok() ? await r.json() : null;
  } catch {
    posts = null;
  }
  if (!Array.isArray(posts)) {
    warnings.push('Could not read the content post list - post detail and canvas skipped.');
    return [];
  }
  if (posts.length === 0) {
    warnings.push('No content posts exist yet - post detail and canvas skipped.');
    return [];
  }

  const token = await page.evaluate((k) => localStorage.getItem(k), TOKEN_KEY);
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  const screens = [[`/content/posts/${posts[0].id}`, 'post-detail']];

  // Look through up to 15 posts for a version with an image; prefer one
  // with layers so the canvas's Layers tab is populated too.
  let best = null;
  for (const summary of posts.slice(0, 8)) {
    const r = await page.request.get(`${apiBase}/content/posts/${summary.id}`, { headers, timeout: 60000 });
    if (!r.ok()) continue;
    const post = await r.json();
    for (const p of post.platforms ?? []) {
      for (const v of p.versions ?? []) {
        if (!v.image_url) continue;
        const hasLayers = !!(v.background_image_link && v.image_layers?.length);
        if (!best || (hasLayers && !best.hasLayers)) {
          best = { post, platform: p.platform, version: v, hasLayers };
        }
      }
    }
    if (best?.hasLayers) break;
  }

  if (best) {
    // Same params EditVersionModal.openCanvasWindow builds.
    const { post, platform, version } = best;
    const params = new URLSearchParams({
      postId: String(post.id),
      imageLink: version.image_url.replace(/^\/content\/images\//, ''),
      imageUrl: `${apiBase}${version.image_url}`,
      version: String(version.version_number),
    });
    if (platform) params.set('platform', platform);
    if (best.hasLayers) {
      params.set('backgroundImageLink', version.background_image_link);
      params.set('layers', JSON.stringify(version.image_layers));
    }
    // Show the post detail of the same post, so the cards have images.
    screens[0] = [`/content/posts/${post.id}`, 'post-detail'];
    screens.push([`/canvas-edit?${params.toString()}`, 'canvas-edit']);
  } else {
    warnings.push('No version with an image found in the first 8 posts - canvas skipped.');
  }
  return screens;
}

async function run() {
  const browser = await chromium.launch();
  try {
    for (const viewport of VIEWPORTS) {
      const context = await browser.newContext({
        viewport: { width: viewport.width, height: viewport.height },
      });
      const page = await context.newPage();

      // Signed-out sign-in page first, in both schemes.
      for (const scheme of SCHEMES) {
        await visit(page, '/login');
        await setScheme(page, scheme);
        await visit(page, '/login');
        await shoot(page, 'login', viewport, scheme);
      }

      await login(page);
      const dynamic = await findDynamicScreens(page);
      const screens = [...SCREENS, ...dynamic];

      for (const scheme of SCHEMES) {
        await setScheme(page, scheme);
        for (const [path, name] of screens) {
          await visit(page, path);
          // The app drops its token when /auth/me fails for any reason (an
          // existing bug - a slow backend plus navigation aborts the call),
          // which lands us on /login. Sign in again and retry once.
          if (new URL(page.url()).pathname === '/login') {
            console.warn(`${name}: signed out mid-run, signing in again`);
            await login(page);
            await setScheme(page, scheme);
            await visit(page, path);
          }
          // A role-gated route redirects away for a non-admin account;
          // don't save a misleading screenshot under that route's name.
          const expected = path.split('?')[0];
          const actual = new URL(page.url()).pathname;
          if (actual !== expected) {
            const msg = `${name}: ${expected} redirected to ${actual} - not saved (is the audit account an Admin?)`;
            if (!warnings.includes(msg)) warnings.push(msg);
            continue;
          }
          await shoot(page, name, viewport, scheme);
        }
      }
      await context.close();
    }
  } finally {
    await browser.close();
  }
  if (warnings.length) {
    console.warn('\nWarnings:');
    for (const w of warnings) console.warn(`  - ${w}`);
  }
}

run().catch((err) => {
  console.error('Screenshot run failed:', err.message);
  process.exit(1);
});
