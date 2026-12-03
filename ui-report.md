# UI Report — Marketing Agent frontend

What this covers: the current state of the frontend in `frontend/`, as of 2026-12-03. Every statement is based on the code; file paths are relative to the repo root unless they start with `src/`, which means `frontend/src/`. Secrets are never copied — where one would appear it reads [redacted]. Sections 1–14 are facts only; opinions are only in section 15.

---

## 1. Stack and tooling

**Frontend folder:** `frontend/`

**Package manager:** npm. `frontend/package-lock.json` exists; there is no `yarn.lock` or `pnpm-lock.yaml`.

**Node version pinned:** None. There is no `.nvmrc` or `.node-version`, and `package.json` has no `engines` field. (The machine this was researched on ran Node v24.19.0; that is not a pin.)

**`frontend/package.json` — scripts, dependencies and devDependencies, verbatim:**

```json
  "scripts": {
    "dev": "vite",
    "build": "tsc -b && vite build",
    "lint": "oxlint",
    "preview": "vite preview",
    "ui-audit:before": "node scripts/ui-audit-screenshot.mjs before",
    "ui-audit:after": "node scripts/ui-audit-screenshot.mjs after"
  },
  "dependencies": {
    "@mantine/core": "^9.8.2",
    "@mantine/dates": "^9.8.2",
    "@mantine/form": "^9.8.2",
    "@mantine/hooks": "^9.8.2",
    "@mantine/notifications": "^9.8.2",
    "@tabler/icons-react": "^3.52.0",
    "dayjs": "^1.11.23",
    "react": "^19.3.1",
    "react-dom": "^19.3.1",
    "react-router-dom": "^7.18.6"
  },
  "devDependencies": {
    "@types/node": "^24.19.2",
    "@types/react": "^19.3.0",
    "@types/react-dom": "^19.3.0",
    "@vitejs/plugin-react": "^6.1.2",
    "oxlint": "^1.90.0",
    "playwright": "^1.65.1",
    "typescript": "~7.0.2",
    "vite": "^8.3.6"
  }
```

**Libraries.** "Declared" is the range in `package.json`; "installed" is the version in `node_modules/<pkg>/package.json`.

| Category | Package | Declared | Installed | Notes |
|---|---|---|---|---|
| React | react / react-dom | ^19.3.1 | 19.3.1 / 19.3.1 | |
| TypeScript | typescript | ~7.0.2 | 7.0.2 | |
| Vite | vite | ^8.3.6 | 8.3.8 | `@vitejs/plugin-react` ^6.1.2, installed 6.3.0 |
| Router | react-router-dom | ^7.18.6 | 7.18.6 | `BrowserRouter` in `src/main.tsx` |
| TanStack Query | None | – | – | No `node_modules/@tanstack` |
| TipTap and extensions | None | – | – | No `node_modules/@tiptap` |
| Canvas / image editing | None (no library) | – | – | `src/components/ImageInpaintEditor.tsx` uses the native `<canvas>` 2D API; `src/components/LayerEditor.tsx` uses absolutely positioned DOM elements |
| MSAL | None | – | – | No `node_modules/@azure` |
| UI kit | Mantine: @mantine/core, notifications, dates, hooks, form | ^9.8.2 | 9.8.2 (all five) | `@mantine/form` is installed but not imported anywhere in `src/` |
| Tailwind | None | – | – | |
| CSS-in-JS | None | – | – | No emotion or styled-components. Mantine's Styles API (JS style objects) is used instead. |
| Icons | @tabler/icons-react | ^3.52.0 | 3.52.0 | |
| Date/time | dayjs | ^1.11.23 | 1.11.23 | Not imported in `src/`; it is a peer of `@mantine/dates`. `DatePickerInput` is used in `src/pages/Topics.tsx`. Other screens format dates with native `toLocaleDateString` / `toLocaleString`. |
| Forms | @mantine/form | ^9.8.2 | 9.8.2 | Not imported. Every form is plain `useState`. |
| Toasts | @mantine/notifications | ^9.8.2 | 9.8.2 | `<Notifications position="top-right" />` in `src/main.tsx` |
| Test tools | playwright | ^1.65.1 | 1.65.1 | Used only by `scripts/ui-audit-screenshot.mjs`, a screenshot harness. There is no `@playwright/test`, no Playwright config and no `test` script. Vitest: None. |
| Lint | oxlint | ^1.90.0 | 1.95.0 | Config: `frontend/.oxlintrc.json` |

### How to run locally

- **Command:** `npm install`, then `npm run dev` in `frontend/`. The backend runs separately from `backend/`: `python -m uvicorn app.main:app --reload --port 8000` (docstring in `backend/app/main.py`).
- **Port:** `frontend/vite.config.ts` sets no `server.port`, so Vite uses its default 5173, or the next free port if 5173 is busy.
- **API base URL:** `src/api.ts:5` reads `import.meta.env.VITE_API_BASE_URL` and falls back to `http://127.0.0.1:8000`.
- **Env variable names:**
  - `VITE_API_BASE_URL`, set in `frontend/.env` and `frontend/.env.example` (value [redacted]).
  - `UI_AUDIT_EMAIL`, `UI_AUDIT_PASSWORD` and `UI_AUDIT_BASE_URL`, read only by `scripts/ui-audit-screenshot.mjs:14-16`.
- **Runs without the backend:** No. There are no mocks or fixtures.
  - Every route except `/login` is wrapped in `ProtectedRoute` (`src/App.tsx`), which needs a token (`src/auth/ProtectedRoute.tsx:9`).
  - Sign-in itself calls the backend.
  - With a stored token but no backend, `GET /auth/me` fails, `AuthContext` removes the token (`src/auth/AuthContext.tsx:31`) and the user lands on `/login`.
- **How sign-in works locally:**
  - The user enters email and password, which go to `POST /auth/login` (`src/api.ts:283-288`). Users are created on the backend with `backend/scripts/create_user.py`.
  - The token returned is stored in `localStorage` under `marketing_agent_token` (`src/auth/AuthContext.tsx:4, 17, 39`).
  - It is sent as an `Authorization: Bearer` header (`src/api.ts:24`) and revalidated on load with `GET /auth/me` (`src/api.ts:291`).
  - There is no MSAL or SSO.

---

## 2. Folder structure

`src/` is at most 2 levels deep. No folder has more than 20 asset files.

```
src/
├── App.tsx
├── api.ts
├── index.css
├── main.tsx
├── tokens.css
├── assets/
│   ├── hero.png
│   ├── react.svg
│   └── vite.svg
├── auth/
│   ├── AuthContext.tsx
│   └── ProtectedRoute.tsx
├── components/
│   ├── EditVersionModal.tsx
│   ├── EmptyState.tsx
│   ├── GenerateContentModal.tsx
│   ├── ImageInpaintEditor.tsx
│   ├── ImageLightbox.tsx
│   ├── ImageTextPlaceholder.tsx
│   ├── LayerEditor.tsx
│   ├── LinkedInPostPreview.tsx
│   ├── NeedsAttention.tsx
│   ├── NotificationBell.tsx
│   └── StatusChip.tsx
├── layout/
│   └── AppLayout.tsx
├── lib/
│   └── statusColors.ts
└── pages/
    ├── Admin.tsx
    ├── Approvals.tsx
    ├── Approved.tsx
    ├── Assets.tsx
    ├── CanvasEditPage.tsx
    ├── Content.tsx
    ├── ContentPostDetail.tsx
    ├── Dashboard.tsx
    ├── Login.tsx
    ├── Sources.tsx
    └── Topics.tsx
```

Other folders in `frontend/`:
- `public/` holds `favicon.svg` and `icons.svg`.
- `scripts/` holds `ui-audit-screenshot.mjs`.
- `docs/` holds UI-audit screenshots and is gitignored.
- `dist/` is build output.

**Entry file:** `frontend/index.html` loads `<script type="module" src="/src/main.tsx">`, so `src/main.tsx` is the entry.

**App component:** `src/App.tsx`.

**Providers** (`src/main.tsx`), outermost first:
1. `StrictMode`
2. `MantineProvider theme={theme} defaultColorScheme="auto"`
3. `<Notifications position="top-right" />`, as a sibling of `BrowserRouter`
4. `BrowserRouter`
5. `AuthProvider` (`src/auth/AuthContext.tsx`)
6. `App`

**Global CSS import order** (`src/main.tsx`):
1. `@mantine/core/styles.css`
2. `@mantine/notifications/styles.css`
3. `@mantine/dates/styles.css`
4. `./index.css`
5. `./tokens.css`

---

## 3. Routes

| Path | Page component file | Purpose | Auth required | Role restriction | Lazy loaded? |
|---|---|---|---|---|---|
| `/login` | `src/pages/Login.tsx` | Sign in | No | None | No |
| `/canvas-edit` | `src/pages/CanvasEditPage.tsx` | Standalone "Edit image" window, opened with `window.open`; no AppLayout | Yes | None | No |
| `/` | `src/pages/Dashboard.tsx` | "Research Agent": generate topics, submit your own | Yes | None | No |
| `/topics` | `src/pages/Topics.tsx` | "Topics": every generated or submitted topic | Yes | None | No |
| `/content` | `src/pages/Content.tsx` | "Content": drafted posts | Yes | None | No |
| `/content/posts/:postId` | `src/pages/ContentPostDetail.tsx` | Post detail and its versions | Yes | None | No |
| `/approved` | `src/pages/Approved.tsx` | "Approved Content" | Yes | None | No |
| `/approvals` | `src/pages/Approvals.tsx` | "Approvals": the review queue | Yes | `marketing_head`, `admin` | No |
| `/assets` | `src/pages/Assets.tsx` | "Brand Assets" | Yes | None | No |
| `/sources` | `src/pages/Sources.tsx` | "Sources" | Yes | None | No |
| `/admin` | `src/pages/Admin.tsx` | "Security Roles" | Yes | `admin` | No |
| 404 / catch-all | None | No `*` route; an unknown path renders nothing | – | – | – |

**How role restriction works:**
- In the frontend, `src/auth/ProtectedRoute.tsx:10` redirects to `/` when `user.role` isn't in `roles`.
- The backend also enforces roles with `require_roles` (defined in `backend/app/auth.py`, used in `backend/app/routers/content.py` and `admin.py`).
- No route uses `React.lazy`; every page is imported statically in `src/App.tsx:2-14`.

**Route definitions** (`src/App.tsx`), verbatim:

```tsx
    <Routes>
      <Route path="/login" element={<Login />} />
      {/* Own top-level route (no AppLayout sidebar/topbar) - opened as a
          separate browser window via window.open, not linked from the
          sidebar, so the canvas editor gets the full window. */}
      <Route
        path="/canvas-edit"
        element={
          <ProtectedRoute>
            <CanvasEditPage />
          </ProtectedRoute>
        }
      />
      <Route
        element={
          <ProtectedRoute>
            <AppLayout />
          </ProtectedRoute>
        }
      >
        <Route path="/" element={<Dashboard />} />
        <Route path="/topics" element={<Topics />} />
        <Route path="/content" element={<ContentPage />} />
        <Route path="/content/posts/:postId" element={<ContentPostDetail />} />
        <Route path="/approved" element={<Approved />} />
        <Route
          path="/approvals"
          element={
            <ProtectedRoute roles={["marketing_head", "admin"]}>
              <Approvals />
            </ProtectedRoute>
          }
        />
        <Route path="/assets" element={<Assets />} />
        <Route path="/sources" element={<Sources />} />
        <Route
          path="/admin"
          element={
            <ProtectedRoute roles={["admin"]}>
              <Admin />
            </ProtectedRoute>
          }
        />
      </Route>
    </Routes>
```

---

## 4. Screen by screen

Every screen except Login and the canvas window renders inside `AppLayout` (`src/layout/AppLayout.tsx`); the shell is described in section 10. Each page body is a `Stack gap="lg" maw={1200} mx="auto"`.

Facts that apply to every screen:
- **Error text keeps JSON quotes.** All API calls go through `request()` in `src/api.ts`, which builds error messages with `JSON.stringify(body.detail)`. A string detail therefore reaches the UI wrapped in double quotes (section 11).
- **Some reads send no auth header.** These `api.ts` functions are called without a token: `listTopics`, `listOwnTopics`, `listSources`, `listContentPosts`, `getContentPost`, `getContentConfig`, `listSelectedContent`, `listAssets`, `getAssetsConfig`.
- **No SSE or EventSource** anywhere in `src/`. Live updates come only from `setInterval` polling: `NotificationBell.tsx` (20 s), `Approvals.tsx` (15 s), `Approved.tsx` (20 s) and `ContentPostDetail.tsx` (20 s).

### 4.1 Sign in — `/login` (`src/pages/Login.tsx`)

- **Layout, top to bottom:** a `Container size={420}`, vertically centred with inline `minHeight: "100svh"`, containing:
  - a violet `ThemeIcon` (sparkles);
  - the title "Marketing Agent";
  - the dimmed subtitle "Dynatech Consultancy";
  - a `Paper withBorder shadow="md" p={30}` holding the form.
- **Controls:**

| Type | Exact label | What it does |
|---|---|---|
| TextInput | "Email" (placeholder "you@dynatechconsultancy.com") | Required, `autoFocus` |
| PasswordInput | "Password" (placeholder "Your password") | Required, has a show/hide toggle |
| Button, filled, fullWidth — **main action** | "Sign in" | Submits; spinner while submitting |

- **Data:**
  - `useAuth().login` calls `api.login`, which sends POST `/auth/login` with `{ email, password }`.
  - The token is stored in localStorage `marketing_agent_token`, then the app navigates to `/`.
  - On a later load, `AuthContext` calls GET `/auth/me`.
- **States:**
  - Loading: button spinner only.
  - Error: `Alert` (red, light) titled "Sign-in failed", with the API message or "Login failed. Please try again."
  - Success: navigates to `/`.
  - Empty: not applicable.
- **Dialogs/toasts:** None.
- **Components:** Mantine only.
- **Visual problems:**
  - Raw padding `p={30}`.
  - Inline `minHeight`.
  - API error appears with JSON quotes.
  - A signed-in user who opens `/login` is not redirected.

### 4.2 Research Agent — `/` (`src/pages/Dashboard.tsx`)

**Layout, top to bottom**
1. **Header:** `Title order={2}` "Research Agent", then dimmed text "Discover trending, source-grounded topics or add your own."
2. **Generator panel** (`Paper withBorder p="lg"`): a row of controls. While a run is in progress it also shows italic text: "A fresh run can take a few minutes (web search + transcript fetching). Feel free to navigate away - a notification will let you know when it's done."
3. **Run summary badges** (after a run):
   - The run status, coloured from `RESEARCH_RUN_STATUS_COLOR`.
   - "{n} topics".
   - "from cache" or "freshly generated".
   - "used web search", when it applies.
4. **Warnings:** an `Accordion` labelled "{n} warning(s)" with an orange triangle, shown only if the run returned warnings. Expanding it lists each warning as dimmed text.
5. **Loading grid:** while running with no result, a `SimpleGrid` of 6 `Skeleton height={160}`.
6. **"Generated Topics"** (`Title order={4}`): a `SimpleGrid` of `Card`s, 1/2/3 columns. Each card shows:
   - a filled violet badge "#{rank}";
   - a light gray badge with the `source_type`;
   - the topic name, bold, clamped to 2 lines;
   - the caption, dimmed, clamped to 4 lines;
   - an `Anchor` "Source" with an external-link icon, opening a new tab.
   - **The score is not shown.**
7. A `Divider`.
8. **"Submit Your Own Topic"** (`Paper`): a violet `ThemeIcon` (pencil-plus) header, then the form in a `Stack maw={520}`.
9. **"Previously Submitted Own Topics"** (`Paper`), shown only when the list isn't empty. Each item is an `Alert variant="light" color="gray"` with:
   - the topic name, bold;
   - a violet dot badge with the author name, or "unknown";
   - the caption, dimmed.

**Controls**

| Type | Exact label | What it does |
|---|---|---|
| Select (w=160) | "Industry" | Only option "IT" (hardcoded `INDUSTRIES = ["IT"]`); can't be deselected |
| NumberInput (w=160) | "Topics to generate" (description "Enter 1 to 10") | Default 10; strictly clamped to 1–10 |
| Switch | "Force fresh run" (description "Ignore today's cached results") | Sends `refresh=true` |
| Button, filled violet, sparkles icon — **main action** | "Generate Topics" | Starts a background research run; spinner while running |
| TextInput | "Topic name" (placeholder "e.g. AI adoption in retail banking") | Required |
| Textarea (rows 2) | "Caption" | Required |
| Textarea (rows 2) | "Short brief" | Required |
| TextInput | "Source link" (description "Optional") | |
| Button, filled, submit | "Add Topic" | Submits your own topic |

**Data**
- `api.listOwnTopics` → GET `/topics/own?industry=IT`, on mount and whenever the industry changes. Errors are swallowed and the list is set to `[]`.
- `api.triggerResearch` → POST `/research/run?industry=…&refresh=…&topics_per_run=…`.
- `api.submitOwnTopic` → POST `/topics/own` with `{ industry, topic_name, caption, short_brief, source_link }`, then reloads the list.
- No navigation and no polling.

**Toasts**

| Trigger | Title | Message |
|---|---|---|
| Generate starts (persistent loading toast) | "Generating topics..." | "This can take a few minutes (web search + transcript fetching). Feel free to keep working." |
| Generate succeeds | "Topics generated" | "{n} topics ready ({status}, {from cache\|freshly generated})" |
| Generate fails (stays open) | "Generation failed" | API message or "Failed to generate topics." |
| Own topic missing caption or brief (yellow) | "Caption and short brief required" | "Please fill in both the caption and the short brief." |
| Own topic saved | "Topic added" | `"{topic_name}" was saved.` |
| Own topic fails | "Could not add topic" | API message or "Failed to submit topic." |

**States**
- Generated topics:
  - Loading: skeleton grid.
  - Error: toast.
  - Empty result (`topics.length === 0`): **not handled** — nothing renders.
- Own topics:
  - Loading: not handled.
  - Error: not handled (silent).
  - Empty: the section is hidden.

**Dialogs:** None.

**Components:** Mantine only, plus shared `lib/statusColors`.

**Visual problems**
- Headings mix `Title order={2}` and `order={4}`.
- A `Divider` separates the panels here, while other pages just stack `Paper`s.
- `Alert` is used as a list-item container.
- Button labels are Title Case ("Generate Topics", "Add Topic") while other screens use sentence case.
- The industry Select has a single option.
- Fixed widths `w={160}`.

### 4.3 Topics — `/topics` (`src/pages/Topics.tsx`)

**Layout, top to bottom**
1. **Header:** `Title order={2}` "Topics", then dimmed text "Every topic the Research Agent has generated, plus anything submitted manually."
2. **Filter panel** (`Paper`): a wrapping row of filters, plus "Clear filters" when any filter is active.
3. **Results panel** (`Paper`):
   - dimmed text "{total} topic(s) found";
   - a `Table` in `Table.ScrollContainer minWidth={900}`, with a sticky header on `var(--surface-subtle)`, `highlightOnHover`, and selected rows tinted `var(--mantine-color-violet-light)`;
   - a centred violet `Pagination` when there is more than one page (page size 12).
4. **Floating selection bar:** an `Affix` at the bottom centre that slides up when at least one row is selected.
5. **Topic detail modal** and **GenerateContentModal** (both below).

**Table columns**
- Checkbox.
- ID ("#{id}").
- Topic: name (bold, clamped to 1 line) over the caption (xs, dimmed, clamped to 1 line), with the full caption in a `Tooltip` (w 320).
- Source (gray badge).
- Score (violet light badge).
- Run ("Run #{id}" outline badge, or "Manual" grape outline badge).
- Origin (icon plus author name, or "Research Agent").
- Date.
- Row actions.

**Controls**

| Type | Exact label | What it does |
|---|---|---|
| Select (w=140) | "Industry" | Only "IT" |
| Select (w=170, clearable) | "Source type" (placeholder "All") | Options come from a separate fetch of up to 500 topics |
| Select (w=200) | "Origin" | "All" / "Generated by Research Agent" / "Submitted by a user" |
| TextInput (w=240) | "Search" (placeholder "Topic name or caption...") | Debounced 350 ms |
| Text + SegmentedControl (xs) | "Date created" with "Single" / "Range" | Switches the date-picker mode |
| DatePickerInput (w=220, clearable) | placeholder "Any date" | **Defaults to today's IST date**; `maxDate` is today |
| DatePickerInput (w=260, range) | placeholder "Any date" | Date range |
| Button, subtle gray | "Clear filters" | Resets every filter except Industry, including the date |
| Checkbox (xs) in header | — | Select or deselect every row on the page (supports indeterminate) |
| Checkbox (xs) per row | aria-label "Select {topic_name}" | Toggles the row |
| ActionIcon, light violet | aria-label and tooltip "View full topic" | Opens the detail modal |
| Button, compact-xs light gray | "Source" (tooltip "Go to this topic's source: {url}") | `window.open(_blank, noopener)` |
| Bar Button, subtle gray xs | "Clear" | Clears the selection |
| Bar Button, filled xs — **main action** | "Send to Content Agent" | Opens GenerateContentModal |

**Data**
- `api.listTopics` → GET `/topics?industry&source_type&is_own_topic&search&date_from&date_to&limit=12&offset`, re-run on every filter or page change. Any filter change resets to page 1.
- `api.listTopics` → GET `/topics?industry=IT&limit=500`, only to build the source-type options. Errors are silent.
- No polling.

**States**
- Loading: 8 skeleton rows (`height={36}`).
- Empty: `EmptyState` "No topics match these filters." with "Try different filters, or clear them to see every topic again.", and a "Clear filters" action only when a filter is active.
- Error: toast "Could not load topics" with the API message or "Failed to load topics."
- Success: the table.

**Topic detail modal** (`Modal size="lg" radius="lg"`, no default close button, overlay blur 8)
- **Header:** a violet gradient band (inline `linear-gradient(135deg, violet-7, violet-9)`) containing:
  - a white `ThemeIcon`;
  - the uppercase xs label "Topic details";
  - `Title order={3}` with the topic name;
  - a close `ActionIcon` whose content is "×", **with no aria-label**;
  - badges "ID #{id}", the source type, "Run #{id}" or "Manual", and the date.
- **Body:**
  - a `RingProgress` (74 px) showing the score, coloured **green if ≥70, yellow if ≥40, red otherwise**;
  - the uppercase label "Relevance score";
  - "Submitted by {author}" or "Generated by Research Agent";
  - a `Divider`;
  - a bordered "Caption" box and, when there is one, a bordered "Short brief" box, each with an uppercase xs label.
- **Footer:**
  - "Close" (default);
  - "Go to source" (default; only shown when there's a link);
  - "Send to Content Agent" (filled, **main action**): closes this modal and opens GenerateContentModal for this topic.

**GenerateContentModal** (`src/components/GenerateContentModal.tsx`)
- **Title:** sparkles icon + "Send to Content Agent".
- **Body text:** "{n} topic(s) selected. The Content Agent will write a caption, hashtags, image text and a short internal description for each."
- **Controls:**
  - Select "Platform" — only "LinkedIn".
  - NumberInput "Versions to generate per topic" (description "Pick {min} to {max}") — default 3; range from GET `/content/config`, falling back to 1–5.
  - Select "Post layout" (description "What the graphic looks like - boxes, a carousel, a one-page explainer, or an event announcement") — options "Auto - let the Content Agent choose", "Headline + 3 boxes", "Carousel", "One-pager", "Event / webinar".
  - Buttons "Cancel" and "Generate" (filled, main action).
- **What "Generate" does:**
  1. Closes the modal at once.
  2. Calls `api.generateContent` → POST `/content/generate` with `{ topic_ids, platform, version_count, layout }`.
  3. Shows a persistent toast "Generating content..." / "Writing {n} post(s) for {platform} ({v} version(s) each). Feel free to keep working - this runs in the background."
  4. Updates the toast to one of:
     - "Content ready" with "{ok} post(s) ready for review[, {fail} failed]."
     - "Content generation failed" with the first error, or "No posts could be generated."
     - "Could not reach the Content Agent" on a network or API error.
     
     When at least one post succeeded, the toast has a white "View in Content" button that navigates to `/content`.
  5. Calls `generateImagesInBackground`, which runs `api.generateImage` → POST `/content/posts/{postId}/generate-image` with `{ platform, version_number }` **one version at a time**.
  6. Shows a second persistent toast for the images:
     - starts as "Generating images..." / "0 of {N} done. Feel free to keep working - this runs in the background.";
     - progresses as "{x} of {N} done[ ({k} failed)].";
     - ends as "Images ready" ("{done} image(s) generated[, {failed} failed].") or "Image generation failed" ("No images could be generated."), with "View in Content" when any image succeeded.
  7. `onGenerated` clears the Topics selection.

**Components:** shared `EmptyState` and `GenerateContentModal`; local `openSource` and `todayIST` helpers.

**Visual problems**
- Many fixed control widths: 140, 170, 200, 240, 220, 260.
- The table has `minWidth` 900.
- The modal uses uppercase labels ("Topic details", "Relevance score", "Caption", "Short brief").
- The score is a violet badge in the table but a traffic-light ring in the modal.
- Row actions mix an `ActionIcon` with a compact-xs text button.
- Checkboxes are xs.
- The modal's close button has no accessible name.
- The default date filter of "today" leaves the list empty on any day without a run.

### 4.4 Content list — `/content` (`src/pages/Content.tsx`)

**Layout, top to bottom**
1. **Header:** `Title order={2}` "Content", then text that is **not dimmed** (unlike most pages): "Posts the Content Agent has drafted from your chosen topics - review the versions and pick one per platform."
2. **Filter panel** (`Paper`): a `SegmentedControl` with "All" / "Awaiting approval" / "Approved".
   - **There is no "Drafting" option**, although `CONTENT_STATUS_COLOR` defines one and new posts are created as "Drafting" (backend `backend/app/routers/content.py`, `_generate_for_topic`).
3. **Card grid** (`SimpleGrid`, 1/2/3 columns). Each `Card` has:
   - a top row with the light status badge (Drafting gray, Awaiting approval yellow, Approved green), the created date (xs), and a delete `ActionIcon` (trash, size sm, red subtle);
   - the topic name (bold, clamped to 2 lines), or "(topic removed)";
   - outline platform badges, coloured by platform status, with a LinkedIn icon;
   - a full-width light Button "Review versions" (**main action**) that navigates to `/content/posts/{id}`.

**Data**
- `api.listContentPosts` → GET `/content/posts?industry=IT` on mount. The status filter is applied client-side. **No polling.**
- `api.deleteContentPost` → DELETE `/content/posts/{id}`, then reload.

**States**
- Loading: 6 skeleton cards (`height={150}`).
- Empty: `EmptyState` "No posts yet." with "Select topics on the Topics page and send them to the Content Agent." **The same text appears when the filter just matches nothing.**
- Error: toast "Could not load content" with the API message or "Failed to load posts."

**Confirmation and toasts**
- The delete `Popover` reads "Delete this post and all its versions? This can't be undone." with "Cancel" (default xs) and "Delete" (red xs).
- Toasts: "Post deleted" / "All its versions were removed." (gray), and "Could not delete this post".

**Components:** shared `EmptyState` and `lib/statusColors`; local `PLATFORM_ICON` map.

**Visual problems**
- The date is xs text.
- The delete icon is size sm.
- The intro text isn't dimmed, unlike other pages.

### 4.5 Content post detail — `/content/posts/:postId` (`src/pages/ContentPostDetail.tsx`)

**Layout, top to bottom**
1. A visually hidden `aria-live="polite"` region that announces actions, such as "Loaded {n} versions for review." and "Version {n} submitted for approval."
2. **Header row:**
   - a back `ActionIcon` (aria-label "Back to Content") that goes to `/content`;
   - `Title order={3}` with the topic name, or "Review versions";
   - the topic caption in xs, dimmed.
3. **Toolbar** (`Paper`):
   - a `SegmentedControl` (xs) "Desktop" / "Mobile", which changes the fold length;
   - a `Switch` (sm) "Compare".
4. **`Tabs`**, one per platform. Each label is the platform name plus an xs status badge.
5. **Panel:** a `SimpleGrid` with 3 columns at md when there is more than one version (otherwise 1), filled with `VersionCard`s (local component in the same file).

**VersionCard, top to bottom**
- **The card itself:** `tabIndex=0`, `role="group"`, aria-label "Version {n}[, chosen]".
- **Header strip:**
  - background is green-light when chosen, gray-light otherwise;
  - a "Version {n}" default badge;
  - when chosen, a filled green "Chosen" badge with a check icon.
- **`NeedsAttention`** (shared), titled "Needs a look". It appears when there's a grounding warning, validation warnings or missing info, and lists:
  - "**Unverified claim(s):** these snippets weren't found in the source material: …";
  - each validation warning;
  - "Needs: …".
- **`LinkedInPostPreview`** (`src/components/LinkedInPostPreview.tsx`):
  - a hardcoded "D" avatar, "Dynatech Consultancy" and "Company Page · Now";
  - the body cut at the fold, with "..." and a "see more" link;
  - once expanded, the link, the hashtags in blue, and "see less";
  - the image as a 220 px clickable box (role="button", aria-label "View full image") plus a "View full image" link;
  - with no image, an `ImageTextPlaceholder` and the xs text "Placeholder only - no image generated yet";
  - Compare mode highlights the first and last sentences.
- **Image brief:** xs italic text "Image brief: …" clamped to 1 line, with the full brief in a tooltip.
- **`GraphicAndVisualDirection`** (local): a `Spoiler` "Show image content" / "Hide" containing:
  - the layout badge;
  - the graphic text as an xs list;
  - "What the image should show", the eye-catcher badge, "Picture: …" and "Avoid: …".
- **Hook badge and character count:** an xs badge "Hook fits" (green) or "Hook too long" (red), then "{n} chars".
- **Post description** in xs text.
- A `Divider`.
- **Action row**, left to right: a group of icon actions, a vertical `Divider`, the delete icon with its popover, then the main button on the right.

**VersionCard controls**

| Type | Label / tooltip | What it does |
|---|---|---|
| ActionIcon, subtle gray (green when copied) | aria-label "Copy caption"; tooltip "Copy caption" / "Copied" | Copies the caption |
| ActionIcon, subtle violet | aria-label "Regenerate"; tooltip "Regenerate (adds a new version, keeps the others)" | Regenerates |
| ActionIcon, subtle violet | aria-label "Generate image"; tooltip "Generate image" / "Regenerate image" | Generates an image |
| ActionIcon, subtle violet | aria-label "Edit"; tooltip "Edit this version (adds a new version)" | Opens EditVersionModal |
| ActionIcon, subtle gray, **disabled** | aria-label "Enhance (coming soon)"; tooltip "Coming soon - the Enhance agent isn't built yet" | Nothing |
| ActionIcon, subtle red | aria-label "Delete version"; tooltip "Delete this version" / "Can't delete the only version" | Opens the delete popover; disabled when only one version is left |
| Button xs — **main action** | "Choose this version" (filled violet) / "Pending approval..." (disabled) / "Chosen" (light green, check icon) | Requests approval, or revokes when chosen. Disabled while pending; when chosen, disabled unless you're marketing_head or admin. Tooltips: "Submit this version for approval" / "Awaiting review by Marketing Head/Admin" / "Click to un-choose" / "Approved - only Marketing Head/Admin can un-choose" |

**Keyboard on a card:** ArrowLeft / ArrowRight move focus between cards. Enter calls the request-approval action **unconditionally**, even when the version is pending or already chosen.

**Data**
- `api.getContentPost` → GET `/content/posts/{id}`, on mount and **silently every 20 s**.
- `api.getContentConfig` → GET `/content/config` for the fold lengths (fallback 200 desktop / 140 mobile).
- `api.requestApproval` → POST `/content/posts/{id}/request-approval` with `{ platform, version_number }`.
- `api.chooseVersion` → POST `/content/posts/{id}/choose-version` (the revoke path).
- `api.regenerateVersion` → POST `/content/posts/{id}/regenerate-version`.
- `api.generateImage` → POST `/content/posts/{id}/generate-image`.
- `api.editVersionManual` → POST `/content/posts/{id}/edit-version-manual` with `{ platform, version_number, caption, hashtags, image_text, post_description, regenerate_image: false, staged_* }`.
- `api.editVersionAI` → POST `/content/posts/{id}/edit-version-ai` with `{ platform, version_number, change_request, regenerate_image: false, staged_* }`.
- `api.deleteVersion` → DELETE `/content/posts/{id}/versions/{n}?platform=…`.
- A `window` "message" listener waits for `{ type: "image-canvas-version-saved" }` from the canvas window, then closes the edit modal and reloads the post.

**States**
- Loading: 3 skeletons (`height={420}`).
- Error: toast "Could not open post" with the API message or "Failed to load this post.", then the text "Post not found.".
- Empty versions: **not handled**.

**Toasts on this screen**

| Action | In progress (persistent) | Success | Failure |
|---|---|---|---|
| Request approval | — | "Submitted for approval" / "Version {n} is now awaiting review by Marketing Head/Admin." (violet) | "Could not submit this version for approval" |
| Revoke | — | "Version un-chosen" / "Version {n} is no longer approved - removed from Approved Content." | "Could not un-choose this version" |
| Regenerate | "Generating a new version..." / "Feel free to keep working - this runs in the background." | "New version generated" / "Added as version {n} - the original was kept." | "Could not regenerate" |
| Generate image | "Generating image..." / same message | "Image generated" / "Version {n} now has an image." | "Could not generate an image" |
| Quick edit | "Saving your edit..." / "Applying your changes. Feel free to keep working." | "Edit saved" / "Added as version {n}." | "Could not save this edit" |
| AI edit | "Edit Agent is working..." / "Rewriting this version. Feel free to keep working." | "Edit applied" / "Added as version {n}." | "Could not apply this edit" |
| Delete version | — | "Version deleted" / "Version {n} was removed." | "Could not delete this version" |
| Canvas save (from the other window) | — | "New version saved" / "Your canvas edit was saved as a new version." | — |

The delete popover reads "Delete version {n}? This can't be undone." with "Cancel" and "Delete" (red).

**EditVersionModal** (`src/components/EditVersionModal.tsx`, `size="lg"`)
- **Title:** "Edit version {n}".
- **Body text:** "This always creates a **new version** - version {n} stays exactly as it is. It runs in the background, so feel free to close this and keep working."
- **Canvas button:** a light violet Button "Open in Canvas, brush-edit the image".
  - Disabled, with tooltip "This version has no image yet", when the version has no image.
  - Otherwise it calls `window.open("/canvas-edit?postId&imageLink&imageUrl&version&platform[&backgroundImageLink&layers]", "canvas-edit-{postId}-{n}", "width=1400,height=900")`.
  - Below it, xs dimmed text: "Saves immediately as its own new version when confirmed there - independent of any caption edits below."
- **Tabs (grow):** "Quick edit" / "Ask AI to edit".
- **Quick edit tab:**
  - Textarea "Caption" (autosize, min 4 rows; the trailing source-link line is stripped before editing).
  - TagsInput "Hashtags" — "Press Enter to add one - shown without the # (added automatically)".
  - TextInput "Image text" — "What should be written on the image".
  - TextInput "Internal note" — "Not shown publicly - just for your own reference".
  - "Cancel" and "Save as new version" (filled, main action).
- **Ask AI to edit tab:**
  - A violet `Alert`: "Describe the change in plain English - e.g. "make it shorter", "open with a question", "add a stronger call to action". The AI stays grounded in the topic's own source material; it won't invent new facts."
  - Textarea "What should change?" (placeholder "e.g. Make the opening hook a question and keep the tone more casual.").
  - "Cancel" and "Apply with AI" (disabled while the text box is empty).
- **Submitting:** both submit paths close the modal at once; progress shows as toasts. The `submitting` prop is always `false` from the parent, so the buttons never show a spinner.

**ImageLightbox** (`src/components/ImageLightbox.tsx`)
- A `Modal size="auto"` with no close button and an overlay at 0.75 opacity.
- Shows `<img alt="Full size">`, capped at 90vw / 90vh.
- Closes on overlay click or Esc.

**Components**
- Shared: `LinkedInPostPreview`, `ImageLightbox`, `EditVersionModal`, `NeedsAttention`, `ImageTextPlaceholder` (via the preview), `lib/statusColors`.
- Local: `VersionCard`, `GraphicAndVisualDirection`, `graphicText`.

**Visual problems**
- Heavy use of xs: badges, metadata, warnings, and the main button itself.
- `Title order={3}` here vs `order={2}` on other pages.
- Six icon-only actions in a row.
- The header strip background is set inline.
- `LinkedInPostPreview` uses inline colours and font sizes (`fontSize: 12`, `fontSize: 14`).
- A fixed 220 px image box.
- "Company Page · Now" is hardcoded.

### 4.6 Canvas edit window — `/canvas-edit` (`src/pages/CanvasEditPage.tsx`, `src/components/ImageInpaintEditor.tsx`, `src/components/LayerEditor.tsx`)

A separate browser window opened from EditVersionModal. It has no `AppLayout` and is guarded by `ProtectedRoute`. Only the toolbars and panels are described here, not the drawing internals.

**Page shell**
- **Header bar** (inline `borderBottom: 1px solid var(--border-default)`):
  - `Title order={4}` "Edit image";
  - xs dimmed text "Post #{id} · {platform} · version {n}";
  - Button (subtle gray, X icon) "Close window", which calls `window.close()`.
- **Tabs:** "AI Edit" (wand icon) and "Layers" (stack icon). Layers is disabled, labelled "Layers (unavailable for this image)", unless the URL carries a background image and layers.
- **Opened without the right URL params, or without a token:** only centred dimmed text: "This window needs to be opened from an existing post version's Edit dialog."
- **Confirm modal "Save as a new version?":**
  - Text: "Do you want to save this edited image as a new version? Version {n} stays exactly as it is either way."
  - Buttons: "No" (default) and "Yes, save as new version" (filled, main action, spinner while saving).
  - **Yes** calls `api.editVersionManual` → POST `/content/posts/{id}/edit-version-manual` with `{ platform, version_number, regenerate_image: false, staged_image_link, staged_background_image_link, staged_layers }`. It then posts a message to the opener, focuses it, and closes itself.
  - **On failure:** toast "Could not save this as a new version".

**AI Edit tab** (`ImageInpaintEditor.tsx`)
- **Canvas (left):** inside a box with border `var(--mantine-color-dark-4)`, radius 8 and height `calc(100vh - 160px)`.
  - **While generating:** a dark overlay `rgba(0,0,0,0.45)` with a violet `Loader`.
  - **After a Fill generation:** a dark box `rgba(0,0,0,0.55)` over the selection holds:
    - 84×84 result thumbnails, each with `title="Use variation {i}"` and **no alt text**;
    - a red round `ActionIcon` with `title="Discard all"` and **no aria-label**.
- **Right panel:** `ScrollArea w={360}` on `var(--surface-subtle)`, separated from the canvas by a `Divider`. Top to bottom:

| Type | Exact label | What it does |
|---|---|---|
| Alert (violet light) | "Describe what should happen, then Generate - optionally brush or draw a capture-area rectangle first to target one specific spot (everything outside it stays exactly as it is); with nothing selected, it applies across the whole image. Name a brand asset (e.g. "add our Microsoft partner badge") to place that exact file instead of generating new pixels." | Instructions |
| SegmentedControl (fullWidth) | "Edit mode": "Fill area (blends into the image)" / "Add as separate sticker" | Generation mode |
| Slider 1–3 (Fill only) | "Variations to generate: {n}" | Default 2 |
| SegmentedControl (fullWidth) | "Brush" / "Select area" | Selection tool |
| Slider 15–200 step 5 (Brush only) | "Brush size" | Default 60 |
| Buttons (default xs, grow) | "Undo stroke", "Clear selection" | Selection editing |
| Textarea (autosize) | "What should appear?" (placeholder "e.g. a small teddy bear") | Prompt |
| Button, filled fullWidth, wand | "Generate" | Disabled while the prompt is empty |
| Divider | label "Generated-image history" | |
| Buttons (default xs, grow) | "Undo edit", "Redo edit" | Steps through results |
| xs text | "Version {i} of {n}" | Shown once there's history |
| Button, **green** filled fullWidth — **main action** | "Use this image" | Disabled until there's an edit; opens the confirm modal |
| Button, default fullWidth | "Close" / "Discard and close" | Closes the window |

- **Data:** `api.inpaintImage` → POST `/content/posts/{id}/inpaint-image` with `{ image_link, prompt, mask_data_url, mode, n, image_brief }`.
- **Toasts:**
  - "Describe the change first" / "Type what should appear - in the area you selected, or across the whole image if nothing's selected." (yellow)
  - "Pick a result" / "Choose a variation over the selected area, or discard it." (blue)
  - "Updated" / "Keep editing another area, or use this image." (green)
  - "Could not edit this area"
- **Visual problems:**
  - The main action is green here but violet everywhere else.
  - Two buttons look like main actions ("Generate" and "Use this image").
  - Several xs buttons.
  - Hardcoded `rgba` overlays and the mask colour `rgba(124, 58, 237, 0.45)`.
  - The canvas border uses a dark-scheme colour even in light mode.
  - The panel is a fixed 360 px wide and the layout doesn't adapt to narrow screens.

**Layers tab** (`LayerEditor.tsx`)
- **Canvas (left):** `width: min(100%, 1000px)` with a dark-4 border. Each layer is an absolutely positioned box:
  - outline is dashed `rgba(124,58,237,0.5)`, or solid violet-5 when selected;
  - text layers use inline colour `#1a1a2e`, an Inter font stack, and `clamp(10px, 3.2cqw, 40px)`;
  - image layers have **no alt text**;
  - the selected layer gets a red round delete `ActionIcon` with **no aria-label**, plus four 12 px corner handles.
- **Right panel** (`ScrollArea w={320}` on `var(--surface-subtle)`), top to bottom:
  - an `Alert`: "Drag to move, drag a corner handle to resize, click the trash icon to delete. Reordering the list below changes which layer sits in front - this fixes overlap. Nothing is saved until you render."
  - "Layers (front to back)": clickable rows, each with an icon, a label ("Headline text", "Logo", or "Asset: {name}") and three sm `ActionIcon`s labelled with `title` only: "Bring forward", "Send backward", "Delete";
  - when the list is empty: "No layers left - the image will show just the background.";
  - Button "Reset to default layout" (default);
  - a `Divider`;
  - Button "Render & use this image" (filled, **main action**);
  - Button "Close" (default).
- **Data:** `api.renderLayers` → POST `/content/posts/{id}/render-layers` with `{ background_image_link, layers }`, then the confirm modal.
- **Error toast:** "Could not render this layout". Loading shows only the button spinner.

### 4.7 Approvals — `/approvals` (`src/pages/Approvals.tsx`; marketing_head or admin only)

**Layout, top to bottom**
1. **Header:** `Title order={2}` "Approvals", then dimmed text: Versions submitted via "Choose this version" - approve to move them into Approved Content, or reject to send them back.
2. **`Paper`** containing a `Table` in `ScrollContainer minWidth={900}`, with a sticky header on `var(--surface-subtle)`.
   - **Columns:**
     - Topic: name or "(topic removed)" (bold, clamped to 1 line) over the caption (xs, dimmed, 1 line); cell `maw={320}`.
     - Platform (violet badge).
     - Version ("Version {n}").
     - Requested by.
     - Requested (`toLocaleString()`).
     - Actions.
   - **The topic is not a link to the post.**

**Controls**

| Type | Exact label | What it does |
|---|---|---|
| Button xs, green filled, check icon — **main action** | "Approve" | Approves; spinner while acting |
| Button xs, `variant="default"` + `color="red"`, X icon | "Reject" | Opens the reject popover |
| Popover Textarea | "Reason (optional)" (placeholder "Why is this being sent back?") | One note state shared by all rows |
| Popover buttons xs | "Cancel" (default), "Reject" (red) | Confirms the rejection |

**Data**
- `api.listApprovalRequests` → GET `/content/approval-requests?status=pending`, on mount and **silently every 15 s**.
- `api.approveRequest` → POST `/content/approval-requests/{id}/approve`.
- `api.rejectRequest` → POST `/content/approval-requests/{id}/reject` with `{ note }`.
- Reloads after each action. No navigation.

**States**
- Loading: 3 skeletons (`height={28}`).
- Empty: `EmptyState` "Nothing pending." with "Approval requests show up here as soon as someone chooses a version."
- Error (non-silent loads only): toast "Could not load approval requests".

**Toasts**
- "Approved" / "That version now shows up in Approved Content." (green)
- "Rejected" / "The requester can submit this version again later." (gray)
- "Could not approve this request"
- "Could not reject this request"

**Components:** shared `EmptyState`.

**Visual problems**
- The Reject trigger uses `variant="default"`, so `color="red"` has no effect and it renders as a neutral button next to a green Approve.
- The action buttons are xs.
- The table has `minWidth` 900.

### 4.8 Approved — `/approved` (`src/pages/Approved.tsx`)

**Layout, top to bottom**
1. **Header:** `Title order={2}` "Approved Content", then text (**not dimmed**): "Every post with a version you've chosen - the final text and image together, in one place, ready for posting."
2. **Search panel** (`Paper`), shown only after loading, when there's at least one item: TextInput "Search by topic" (placeholder "Topic name...", `maw={360}`) with a clear `ActionIcon` (aria-label "Clear search").
3. **Card grid** (1/2/3 columns). Each `Card` (padding 0) contains:
   - The image (200 px tall, `cursor: zoom-in`, background `var(--mantine-color-dark-6)`) on a `Box onClick` that opens `ImageLightbox`. The box has **no role, no tabIndex and no keyboard handler**. With no image, an `ImageTextPlaceholder` (200 px) shows instead.
   - A green platform badge with an icon, and a filled violet "Version {n}" badge (**size md**, where other screens use sm).
   - The topic name at `fw={800}`, clamped to 2 lines.
   - The caption, clamped to 4 lines.
   - The hashtags in blue xs.
   - A `Divider`.
   - "{chosen_by} · {date}" in xs.
   - A copy `ActionIcon` (aria-label "Copy caption"; tooltip "Copy caption" / "Copied").

**Data:** `api.listSelectedContent` → GET `/content/selected?industry=IT`, on mount and **silently every 20 s**. Search filters client-side by topic name. No navigation.

**States**
- Loading: 3 skeletons (`height={320}`).
- Empty: `EmptyState` "Nothing approved yet." with "Choose a version on the Content page and it will show up here." **This copy doesn't mention the approval step that is now required.**
- No match: `EmptyState` `No approved content matches "{search}".` with "Try a different search, or clear it to see everything again.", plus a "Clear search" action.
- Error: toast "Could not load approved content" with the API message or "Failed to load."

**Components:** shared `ImageLightbox`, `ImageTextPlaceholder`, `EmptyState`.

**Visual problems**
- Font weight 800 is used only here.
- Badge sizes are mixed (sm and md).
- The clickable image can't be reached by keyboard.
- The metadata line is joined with a middle dot.
- The intro text isn't dimmed.

---

## 5. Create-post flow

There is no wizard, stepper or store. The flow is a chain of separate routes and dialogs. Each step's state lives in local React `useState` in the page that owns it, or in the backend database.

### 5.1 Steps in order

| # | Step | Where | How the step is stored | How to go back | Kept between steps | On page refresh |
|---|---|---|---|---|---|---|
| 1 | Research (generate topics) | `/`, `src/pages/Dashboard.tsx` | Local state (`result`, `running`, `industry`, `topicsPerRun`, `forceRefresh`) | Sidebar / browser back | Nothing in the frontend. Topics are saved by the backend and appear on `/topics`. | `result` is lost. `api.getTodaysTopics` exists in `src/api.ts` but is never called, so the page shows no previous run. |
| 2 | Pick topics | `/topics`, `src/pages/Topics.tsx` | Local state: filters, `page`, `selectedIds` (Set), the detail modal | Sidebar / browser back | `selectedIds` is cleared after a successful generation (`handleGenerated`) | Filters reset to Industry "IT" and date = today (IST); the selection is lost |
| 3 | Send to Content Agent | `src/components/GenerateContentModal.tsx`, a modal opened from Topics (bulk bar or detail modal) | Local state in the modal (`platform`, `versionCount`, `layout`); the modal closes as soon as you click Generate | "Cancel" or closing the modal | Modal inputs persist while `/topics` stays mounted | An in-flight request keeps running on the server, but its toast is lost if the tab reloads |
| 3a | Automatic image generation | Same file, `generateImagesInBackground` | A background JS loop plus a progress toast | n/a | n/a | The loop stops on reload; versions not yet processed get no image |
| 4 | Review posts | `/content`, `src/pages/Content.tsx` | Local `statusFilter` | Sidebar | — | Filter resets to "All" |
| 5 | Review versions | `/content/posts/:postId`, `src/pages/ContentPostDetail.tsx` | URL param `postId`; local `activeTab`, `device`, `compareMode`, `expanded`, `editingVersion` | Back-arrow ActionIcon ("Back to Content", `navigate("/content")`) or browser back | — | The post reloads from the URL; device, compare and expanded reset |
| 6 | Edit a version | `src/components/EditVersionModal.tsx`, a modal | Local form state, reset from the version each time the modal opens | "Cancel" or closing the modal | — | Unsaved edits are lost |
| 7 | Canvas image edit | `/canvas-edit?…`, `src/pages/CanvasEditPage.tsx`, opened with `window.open` | URL query params `postId`, `imageLink`, `imageUrl`, `version`, `platform`, plus optional `backgroundImageLink` and `layers` (JSON) | "Close window" (`window.close()`) or closing the tab | Saves a new version through the API, then `postMessage`s the opener (`type: "image-canvas-version-saved"`) | Reloads from the URL with the original image; generated variations and the in-window history are lost |
| 8 | Request approval | "Choose this version" in VersionCard (`ContentPostDetail.tsx`) | A backend `approval_requests` row, plus the `pending_approval` flag on the version | n/a | n/a | Persists (it's in the backend) |
| 9 | Review approvals | `/approvals`, `src/pages/Approvals.tsx` | Local `requests`, polled every 15 s | Sidebar | — | Reloads from the API |
| 10 | Approved | `/approved`, `src/pages/Approved.tsx` | Local `items` and `search`, polled every 20 s | Sidebar | — | Reloads from the API; search resets |

### 5.2 Platform and industry selection

- **Industry:** single choice from a hardcoded constant, `const INDUSTRIES = ["IT"];`. The constant is declared separately in `Dashboard.tsx:40`, `Topics.tsx:50` and `Sources.tsx`. `Content.tsx:48` hardcodes `listContentPosts({ industry: "IT" })`, and `Approved.tsx:49` hardcodes `listSelectedContent("IT")`.
- **Platform:** single choice, `const PLATFORMS = ["LinkedIn"];` (`GenerateContentModal.tsx:10`), shown as a `Select` labelled "Platform".
  - The backend seeds `("LinkedIn", True), ("Instagram", False), ("Facebook", False)` (`backend/app/db/init_db.py:11-15`). Instagram and Facebook are not shown in the UI at all.
  - There is no "coming soon" option. A disabled platform is rejected server-side with `platform {name!r} is not enabled yet` (`backend/app/routers/content.py:355`).

### 5.3 Topic

- **Research results.** "Generate Topics" (`Dashboard.tsx:198`) calls `POST /research/run?industry=&refresh=&topics_per_run=`. Progress shows as:
  - a persistent loading toast, "Generating topics..." / "This can take a few minutes (web search + transcript fetching). Feel free to keep working." (`Dashboard.tsx:81-88`);
  - the button's loading state;
  - the italic text "A fresh run can take a few minutes…";
  - 6 skeletons (160 px) while running with no result.
- **Cache info.** A Switch "Force fresh run" (description "Ignore today's cached results") sends `refresh=true`. After a run, badges show the status, "{n} topics", "from cache" or "freshly generated", and "used web search" (when `used_web_search` is true). There is no "researched today" timestamp: `ist_date` and `generated_at_utc` are returned by the API but not shown on the Dashboard.
- **Own topic.** The "Submit Your Own Topic" form on the Dashboard (Topic name, Caption, Short brief, Source link) posts to `POST /topics/own`. On Topics, both kinds share one table:
  - the "Origin" filter offers "All" / "Generated by Research Agent" / "Submitted by a user";
  - the Run column shows "Run #{id}" or "Manual".
- **Time zone.** Topics defaults its date filter to today in IST (`Topics.tsx:66-68`, `toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" })`). The backend filters dates in IST (`backend/app/routers/topics.py:56-59`; `backend/research_agent/cache.py:25` `IST = timezone(timedelta(hours=5, minutes=30))`). No IST label is shown anywhere.

### 5.4 Content and versions

- **Generation inputs** (GenerateContentModal):
  - "Platform";
  - "Versions to generate per topic" — min/max from `/content/config` (fallback 1–5), default 3;
  - "Post layout" — "Auto - let the Content Agent choose" plus layouts from config (fallback `headline_boxes`, `carousel`, `one_pager`, `event_or_webinar`).
- **Version fields** (`ContentVersion`, `src/api.ts:184-212`): `version_number`, `caption`, `hashtags`, `image_text`, `post_description`, `facts_used`, `unsupported_snippets`, `grounding_warning`, `validation_warnings`, `image_brief`, `image_url`, `background_image_link`, `image_layers`, `is_chosen`, `is_approved`, `pending_approval`, `layout`, `graphic`, `missing_info`, `visual_direction`, `source_page_used`, `source_status`.
- **Displayed per version** (VersionCard, `ContentPostDetail.tsx:640-912`):
  - the "Version N" badge and the "Chosen" badge;
  - the "Needs a look" notice (unverified claims, validation warnings, "Needs: …");
  - the LinkedIn preview;
  - "Image brief: …" with a tooltip;
  - the "Show image content" spoiler (layout badge, graphic lines, "What the image should show");
  - the "Hook fits" / "Hook too long" badge and "{n} chars";
  - `post_description`.
- **How a version is chosen.** "Choose this version" calls `POST /content/posts/{id}/request-approval` for every role.
  - While a request is pending the button reads "Pending approval..." and is disabled.
  - Once chosen it reads "Chosen" (green). It is clickable only for marketing_head or admin, and clicking it revokes the choice via `POST /content/posts/{id}/choose-version`, with no confirmation.
- **How a version is edited.** The Edit icon opens EditVersionModal. Every edit creates a new version.
  - "Quick edit" tab: Caption, Hashtags (TagsInput), Image text, Internal note, then "Save as new version" → `POST /content/posts/{id}/edit-version-manual`.
  - "Ask AI to edit" tab: "What should change?", then "Apply with AI" (disabled while empty) → `POST /content/posts/{id}/edit-version-ai`.
- **Other version actions:**
  - Regenerate → `POST …/regenerate-version`.
  - Generate image → `POST …/generate-image`.
  - Delete → `DELETE …/versions/{n}?platform=`, with a popover confirmation; disabled when it's the only version.
  - Copy caption.
- **Approval:** see 5.9.

### 5.5 Image step and the image canvas

- **Automatic images.** After "Send to Content Agent" succeeds, `generateImagesInBackground` (`GenerateContentModal.tsx`) calls `generateImage` one version at a time. Its toast reads "Generating images..." → "{done+failed} of {n} done." → "Images ready" or "Image generation failed".
- **Manual image.** The "Generate image" / "Regenerate image" icon on each version.
- **Library:** None. Editing uses plain HTML `<canvas>` with its 2D context (`src/components/ImageInpaintEditor.tsx`) and positioned DOM overlays (`src/components/LayerEditor.tsx`). There is no canvas or image npm package.
- **Entry point.** "Open in Canvas, brush-edit the image" in EditVersionModal. It is disabled with tooltip "This version has no image yet" when the version has no image.
- **"AI Edit" tab tools:**
  - **Edit mode:** "Fill area (blends into the image)" or "Add as separate sticker".
  - **Variations:** a slider, 1–3, in Fill mode only.
  - **Selection tool:** "Brush", or "Select area" (a rectangle with 8 resize handles that can also be moved).
  - **Brush size:** 15–200.
  - **"Undo stroke" / "Clear selection".**
  - **Prompt:** "What should appear?".
  - **"Generate"** → `api.inpaintImage`.
  - **Asset insertion:** naming a brand asset in the prompt places that file (per the panel's Alert text).
  - **Fill results** appear as 84×84 thumbnails over the selection, with a "Discard all" icon.
  - **History:** "Undo edit" / "Redo edit" and "Version X of Y".
  - **"Use this image"** (green) opens a confirm Modal; "Yes, save as new version" → `POST …/edit-version-manual` with the staged image.
- **"Layers" tab tools:**
  - The tab is enabled only when the version has `background_image_link` and layers.
  - Layers can be dragged, resized from 4 corner handles, or deleted with a red trash icon.
  - The layer list has "Bring forward" / "Send backward" / "Delete" per row.
  - "Reset to default layout".
  - "Render & use this image" → `api.renderLayers`, then the same confirm modal.
- **How colours are set:** there is no user colour control; all values are hardcoded.
  - Selection overlay `rgba(124, 58, 237, 0.45)`.
  - Rectangle outline `#ffffff`; handle stroke `rgba(124, 58, 237, 0.9)`.
  - Generating overlay `rgba(0,0,0,0.45)`; thumbnail backdrop `rgba(0,0,0,0.55)`.
  - Layer text `#1a1a2e`, in the Inter/system stack, bold, `clamp(10px, 3.2cqw, 40px)`.
  - Layer outline `1px dashed rgba(124,58,237,0.5)`, or `2px solid var(--mantine-color-violet-5)` when selected.

### 5.6 Text editor

- **TipTap:** None (not in `package.json`). Editing uses Mantine `Textarea`, `TextInput` and `TagsInput` in `EditVersionModal.tsx`.
- **Enhance floating menu:** None. The only trace is a disabled ActionIcon with `aria-label="Enhance (coming soon)"` and tooltip "Coming soon - the Enhance agent isn't built yet" (`ContentPostDetail.tsx:844-848`).

### 5.7 Preview

`src/components/LinkedInPostPreview.tsx` is a hand-built imitation of a LinkedIn post:

- **Header:** a 32 px violet circle with "D", then "Dynatech Consultancy" and "Company Page · Now".
- **Caption:** `splitCaptionAndLink` moves a trailing URL line out of the body. The body is cut at `foldChars` — from `/content/config`, falling back to 200 desktop / 140 mobile (`ContentPostDetail.tsx:51-59`), switched by the "Desktop" / "Mobile" control — followed by "..." and a "see more" button.
- **Expanded:** the link in blue, the hashtags in blue, and "see less".
- **Compare mode:** when expanded, the first sentence is bold and underlined in violet, and the last sentence is bold, italic and violet.
- **Image:** a single image in a 220 px box with object-fit cover, clickable to `ImageLightbox`, plus a "View full image" link. With no image, `ImageTextPlaceholder` (a violet-7 → grape-6 gradient with the image text) and "Placeholder only - no image generated yet".
- **Multi-image / PDF / carousel preview:** None. A carousel layout's slides appear only as text lines inside the "Show image content" spoiler.

### 5.8 Post now / schedule

None. There is no publish, post-now or scheduling UI, no posting date or time inputs, and no time-zone labels. Other dates use the browser's local time zone with no label: `toLocaleDateString()` in Content, Sources and Approved, and `toLocaleString()` in Approvals and NotificationBell.

### 5.9 Approval chain

1. **Request.** Any user clicks "Choose this version". The backend then:
   - creates a pending `ApprovalRequest`;
   - sets the post/platform status to "Awaiting approval" (`_recompute_status`);
   - creates one notification per marketing_head/admin user: `{name} requested approval for "{topic}" ({platform}, version {n}).`, linking to `/content/posts/{id}`.
   
   The requester sees the toast "Submitted for approval" / "Version {n} is now awaiting review by Marketing Head/Admin."
2. **Review screen.** `/approvals` (`src/pages/Approvals.tsx`); the route and the nav item are restricted to `marketing_head` and `admin`.
   - Table columns: Topic (name and a one-line caption), Platform, Version, Requested by, Requested.
   - Actions: "Approve" (green) and "Reject", which opens a popover with a "Reason (optional)" Textarea and "Cancel" / "Reject".
   - Approve → `POST /content/approval-requests/{id}/approve` marks the version chosen and adds it to Approved.
   - Reject → `POST …/reject` with `{note}`. The status reverts to "Drafting" if nothing else is pending or chosen.
3. **Rejection comments.** They are stored in `review_note` but shown nowhere. The Approvals page lists only `status=pending`, and the requester gets no notification on approve or reject: notifications are created only in `request_approval`.
4. **Reviewer edits.** None on the Approvals page, which has no link to the post. A reviewer can open the post from a notification and use Edit, but that creates a new version, while the pending request still points at the original version number.
5. **Director step.** None. There are two approver roles, `marketing_head` and `admin`, and either one can approve.
6. **Revoke.** A marketing_head or admin clicks "Chosen" on a version. This toggles `choose-version`, which the backend gates with `require_roles("marketing_head", "admin")`. There is no confirmation.

---

## 6. Posts list and statuses

### Status values exactly as in code

**Post and platform status.** Backend `Post.status` and `PostPlatform.status` (`backend/app/db/models.py:190, 204`) are `String(30), default="Drafting"`. The values come from `backend/app/routers/content.py:641-661`:

```python
def _recompute_status(session, post: Post, platform: Platform, versions: list[PostVersion]) -> None:
    ...
    any_chosen = any(v.is_chosen for v in versions)
    if any_chosen:
        new_status = "Approved"
    else:
        has_pending = (
            session.query(ApprovalRequest)
            .filter_by(post_id=post.id, platform_id=platform.id, status="pending")
            .first()
            is not None
        )
        new_status = "Awaiting approval" if has_pending else "Drafting"
```

- New posts are created with `status="Drafting"` (`content.py:425, 430`).
- Posts created before this logic existed can still hold "Awaiting approval" with no pending request; the existing data was not migrated.
- The frontend types status as plain `string` (`src/api.ts:235-252`, `status: string`). There is no union type.

**Other status fields:**
- **Approval request:** `ApprovalRequest.status` is `default="pending"  # pending|approved|rejected` (`models.py:356`). The frontend types `ApprovalRequestItem.status` as `string`.
- **Research run:** `status: "ok" | "partial" | "failed" | "in_progress";` (`src/api.ts:80`); the backend comment in `models.py:142` reads `# ok | partial | failed | in_progress`.
- **Job:** `models.py:373` has `default="queued"  # queued | running | succeeded | failed`. Not shown in the UI.
- **Version:** there is no status field. A version's state comes from booleans:
  - `is_chosen`;
  - `is_approved`, which is always set equal to `is_chosen`;
  - `pending_approval`, computed in `_version_dict` (`content.py:108-110`).

### Colour maps (`src/lib/statusColors.ts`, verbatim)

```ts
export const CONTENT_STATUS_COLOR: Record<string, string> = {
  Drafting: "gray",
  "Awaiting approval": "yellow",
  Approved: "green",
};

export const RESEARCH_RUN_STATUS_COLOR: Record<string, string> = {
  ok: "green",
  partial: "yellow",
  failed: "red",
  in_progress: "violet",
};

export const CHOSEN_BADGE_COLOR = "green";

export const AUTO_COMPOSITABLE_COLOR = "green";
export const NOT_AUTO_COMPOSITABLE_COLOR = "gray";

export function hookFitsColor(fits: boolean): string {
  return fits ? "green" : "red";
}
```

### How each is shown today

| Value | Where | Rendering |
|---|---|---|
| Post status (Drafting / Awaiting approval / Approved) | `Content.tsx:115-117` | Mantine `Badge variant="light" size="sm"`, raw status text, colour from `CONTENT_STATUS_COLOR` (unknown values → gray) |
| Platform status | `Content.tsx:164-172` | `Badge variant="outline"` whose **text is the platform name**; the status is carried by **colour alone** |
| Platform status | `ContentPostDetail.tsx:574-576` | Light `Badge size="xs"` with the status text, inside the platform tab |
| Version chosen | `ContentPostDetail.tsx:722, 730-734` | Header background `var(--mantine-color-green-light)` (gray-light otherwise), a filled green "Chosen" badge with a check icon, and the footer button "Chosen" (light green) |
| Version pending | `ContentPostDetail.tsx:897-905` | Disabled filled violet button "Pending approval..." with tooltip "Awaiting review by Marketing Head/Admin"; no badge |
| Version neither | same | Filled violet "Choose this version", tooltip "Submit this version for approval" |
| Hook length | `ContentPostDetail.tsx:789-791` | Light xs badge "Hook fits" (green) / "Hook too long" (red) |
| Research run status | `Dashboard.tsx:216-218` | Light badge showing the raw value (`ok`, `partial`…) in its map colour; the success toast uses the same colour |
| Approval request | `Approvals.tsx` | Only pending requests are listed; approved and rejected are never shown |
| Notification read state | `NotificationBell.tsx:105-112` | Unread: `var(--mantine-primary-color-light)` background, weight 600 |

### Posts list (`src/pages/Content.tsx`)

- **Layout:** a card grid (`SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}`), not a table. Each card shows:
  - the status badge;
  - the created date (`toLocaleDateString()`);
  - a delete icon;
  - the topic name or "(topic removed)";
  - platform badges;
  - a full-width light "Review versions" button.
- **Columns:** None (not a table).
- **Filters:** a SegmentedControl "All" / "Awaiting approval" / "Approved", filtering client-side on `post.status`. "Drafting" isn't offered.
- **Sorting:** none client-side. The backend orders by `Post.created_at.desc()` (`list_posts` in `content.py`).
- **Pagination:** None; the whole list loads at once.
- **Row actions:**
  - Delete, with the popover "Delete this post and all its versions? This can't be undone." and "Cancel" / "Delete" → `DELETE /content/posts/{id}`.
  - "Review versions" → `/content/posts/{id}`.
  - Retry, unschedule and repost: None.
- **Failure-reason display:** None; there is no failed post status.
- **Refresh / polling:** loads once on mount and reloads after a delete. No polling.
- **Empty state:** the same "No posts yet." / "Select topics on the Topics page and send them to the Content Agent." whether there are no posts at all or the filter matches nothing.

---

## 7. Other screens

### 7.1 Brand Assets — `/assets` (`src/pages/Assets.tsx`)

**Layout**
- `Title order={2}` "Brand Assets", then the dimmed paragraph "Logos, badges, icons, fonts - anything the Visual Agent should know about. Every file here is stored and used exactly as uploaded: no AI model ever redraws or alters a single pixel of it, only the generated background image is composited around it by plain code."
- **"Upload an asset"** `Paper`:
  - a violet `Alert` with naming guidance from GET `/assets/config`. Fallback text: "Use a short, specific name the Visual Agent can recognize later - e.g. "Microsoft Solutions Partner Badge", not "badge1" or "final_v2". In the description, say when it should be used.";
  - the form, in a `Stack maw={480}`.
- **"Library"** `Paper`: a grid of 1/2/4 columns.

**Upload form controls**
- FileButton/Button (light) "Choose file (image, SVG, font, or PDF brand guide)". Accepts `image/*,.svg,.ttf,.otf,.woff,.woff2,.pdf`.
- TextInput "Name" (required). Description "Short and specific - this is what the Visual Agent matches against a post's topic"; placeholder 'e.g. "Microsoft Solutions Partner Badge"'.
- Select "Type". Options come from config, falling back to `logo, badge, icon, background, font, voice_guide, other`; default "badge".
- TextInput "Custom type name", shown only when the type is "other".
- Textarea "Description / usage note" (required). Description: 'Say when this should be used, e.g. "only for posts about Microsoft partnership or certifications"'.
- Button "Upload" (submit, main action).

**Library card**
- A 120 px preview: the image, or a file icon with ".{ext}".
- The name, clamped to 1 line.
- A delete `ActionIcon` (aria-label "Delete asset", tooltip "Delete"). Its popover reads 'Delete "{name}"? This can't be undone.' with "Cancel" / "Delete".
- An xs type badge.
- An xs badge "Eligible for auto-placement" (green outline) or "Reference only" (gray outline), each with an explanatory tooltip.
- The description in xs, clamped to 2 lines.

**Data:** GET `/assets` (no polling), GET `/assets/config`, POST `/assets/upload` (multipart), DELETE `/assets/{id}`.

**States**
- Loading: 4 skeletons (`height={180}`).
- Empty: an inline row (not `EmptyState`) reading "No assets uploaded yet."
- Error: toast "Could not load assets".

**Toasts**
- Validation, all yellow:
  - "No file selected" / "Please choose a file to upload."
  - "Name too short" / "Give this asset a short, specific name (at least 3 characters) - see the guidance above."
  - "Type required" / "Choose or enter an asset type."
  - "Description required" / "Say when this asset should be used - see the guidance above."
- Results:
  - "Asset uploaded" / {name}
  - "Upload failed"
  - "Asset deleted" / "Removed from the brand asset library."
  - "Could not delete this asset"

**Visual problems**
- Mostly xs badges and text.
- The empty state uses a different pattern from the other pages.
- The preview background is set inline.

### 7.2 Sources — `/sources` (`src/pages/Sources.tsx`)

**Layout**
- `Title order={2}` "Sources", then dimmed text "Fixed sources the Research Agent draws topics from, plus anything you upload."
- A `Paper` with Select "Industry" (w 160, only "IT") and a `Table` (`ScrollContainer minWidth={600}`). Columns:
  - Type (violet badge);
  - Category;
  - Name / URL (the filename, or an `Anchor` to the URL);
  - Added (date).
- An **"Upload a Source"** `Paper`, with the form in a `Stack maw={480}`:
  - FileButton "Choose file (PDF, Excel, Word, or text)". Accepts `.pdf,.xlsx,.xls,.docx,.doc,.txt,.csv`; the chosen file name shows below in xs.
  - TextInput "Category" (required).
  - TextInput "Note" (description "Optional").
  - Button "Upload" (main action).

**Data:** GET `/sources?industry=IT` (no token, no polling) and POST `/sources/upload` (multipart).

**States**
- Loading: 3 skeletons (`height={28}`).
- Empty: an inline row reading "No sources yet for this industry."
- Error: toast "Could not load sources".

**Toasts**
- "No file selected" / "Please choose a file to upload." (yellow)
- "Category required" / "Please enter a category for this source." (yellow)
- "Source uploaded" / {file name}
- "Upload failed"

### 7.3 Security Roles — `/admin` (`src/pages/Admin.tsx`; admin only)

- **Layout:**
  - `Title order={2}` "Security Roles", then dimmed text "Assign who can submit for approval (User), review and approve/reject (Marketing Head), or also manage roles (Admin)."
  - A `Paper` holding a `Table` (no `ScrollContainer`) with columns Name | Email | Role.
- **Controls:** a Select per row (w 200) with "User" / "Marketing Head" / "Admin".
  - Changing it saves immediately: the change is shown at once and reverted if the save fails.
  - The Select is disabled while saving.
  - There is no save button and no confirmation.
- **Data:** GET `/admin/users` (no polling) and PATCH `/admin/users/{id}/role` with `{ role }`.
- **States:**
  - Loading: 3 skeletons.
  - Empty: `EmptyState` "No users found." / "No login users exist yet."
  - Error: toast "Could not load users".
- **Toasts:** "Role updated" / "Takes effect on their next refresh.", and "Could not update this role". The backend error for removing the last admin arrives through the same toast.
- **Visual problems:** the table has no scroll container, so it can overflow on narrow screens.

### 7.4 Unknown routes (404)

None. `src/App.tsx` has no `path="*"` route, so an unknown URL renders nothing: no shell and no message.

### 7.5 Error pages / error boundary

None. There's no `ErrorBoundary` or `errorElement` anywhere in `src/`, so a render error leaves a blank page.

### 7.6 Route-guard states (`src/auth/ProtectedRoute.tsx`)

- **While auth loads:** renders `<div className="centered-page">Loading...</div>`. The class `centered-page` isn't defined in `src/index.css` or `src/tokens.css`, so this is unstyled text in the top-left corner.
- **No token:** redirects to `/login`.
- **Role mismatch** (`/approvals`, `/admin`): silently redirects to `/` with no message.

### 7.7 Not routed

`NotificationBell` (`src/components/NotificationBell.tsx`) is part of the header (section 10). There are no other pages under `src/pages/`.

---

## 8. Shared components

| Component | File | Props summary | Screens using it (importing files) | Styling method |
|---|---|---|---|---|
| AppLayout | `src/layout/AppLayout.tsx` | none (renders `<Outlet/>`) | 1 (`App.tsx`; wraps 8 routes) | Mantine AppShell; inline `style` on the menu target |
| ProtectedRoute | `src/auth/ProtectedRoute.tsx` | `children`, `roles?: string[]` | `App.tsx` (4 uses) | Plain `<div className="centered-page">`, a class with no CSS rule |
| NotificationBell | `src/components/NotificationBell.tsx` | none | 1 (AppLayout) | Mantine Menu / Indicator / ActionIcon; inline `style` with CSS variables |
| EmptyState | `src/components/EmptyState.tsx` | `icon`, `title`, `description`, `actionLabel?`, `onAction?` | 5 (Admin, Approvals, Approved, Content, Topics) | Mantine; `styles` prop with token variables (`--surface-subtle`, `--border-default`, `--text-tertiary`) |
| NeedsAttention | `src/components/NeedsAttention.tsx` | `children`, `title?`, `tone?: "warning" \| "danger"` | 1 (ContentPostDetail) | Mantine Alert; `styles` with `--status-*` variables |
| StatusChip | `src/components/StatusChip.tsx` | `tone`, `children` | **0 (unused)** | Mantine Badge; `styles` with `--status-*` variables |
| ImageTextPlaceholder | `src/components/ImageTextPlaceholder.tsx` | `imageText`, `height`, `radius?`, `mt?` | 2 (LinkedInPostPreview, Approved) | Inline `style` gradient using Mantine colour variables |
| ImageLightbox | `src/components/ImageLightbox.tsx` | `src`, `onClose` | 2 (Approved, ContentPostDetail) | Mantine Modal plus inline `style` on `<img>` |
| LinkedInPostPreview | `src/components/LinkedInPostPreview.tsx` | `body`, `link`, `hashtags`, `imageText`, `imageSrc?`, `foldChars`, `expanded`, `compareMode?`, `onToggleExpand`, `onImageClick?`; also exports `splitCaptionAndLink`, `hookFits` | 1 (ContentPostDetail) | Mantine plus inline `style` |
| EditVersionModal | `src/components/EditVersionModal.tsx` | `opened`, `onClose`, `version`, `submitting`, `postId`, `platform?`, `onManualSubmit`, `onAISubmit` | 1 (ContentPostDetail) | Mantine props |
| GenerateContentModal | `src/components/GenerateContentModal.tsx` | `topicIds`, `opened`, `onClose`, `onGenerated` | 1 (Topics) | Mantine props |
| ImageInpaintEditor | `src/components/ImageInpaintEditor.tsx` | `token`, `postId`, `initialImageUrl`, `initialImageLink`, `onApply`, `onClose` | 1 (CanvasEditPage) | Mantine, inline `style`, canvas 2D colour literals |
| LayerEditor | `src/components/LayerEditor.tsx` | `token`, `postId`, `backgroundImageLink`, `backgroundImageUrl`, `initialLayers`, `onApply`, `onClose` | 1 (CanvasEditPage) | Mantine plus heavy inline `style` |
| GraphicAndVisualDirection *(local)* | `src/pages/ContentPostDetail.tsx:86` | `layout`, `graphic`, `visualDirection` | 1 | Mantine |
| VersionCard *(local)* | `src/pages/ContentPostDetail.tsx:640` | 22 props (state flags and callbacks) | 1 | Mantine plus inline `style` |

### Duplicates: different implementations of the same thing

- **Empty states — five treatments:**
  - The `EmptyState` component, on 5 pages.
  - An inline icon+text Group in `Assets.tsx:241-246` ("No assets uploaded yet.") and in `Sources.tsx` ("No sources yet for this industry.").
  - Plain Text in `NotificationBell.tsx:94-96` ("No notifications yet."), `LayerEditor.tsx:363-367` and `ContentPostDetail.tsx:621` ("Post not found.").
- **Delete/confirm popovers:** the same hand-built Popover with text and Cancel/Delete is repeated in `Content.tsx:122-154`, `ContentPostDetail.tsx:851-879` and `Assets.tsx:279-312`, with a Reject variant in `Approvals.tsx:177`. It isn't a shared component.
- **Modals — Mantine Modal set up five different ways:**
  - `EditVersionModal` and `GenerateContentModal`: overlay 0.55, blur 6.
  - The Topics detail modal (`Topics.tsx:448`): 0.6, blur 8, `radius="lg"`, a custom gradient header, `withCloseButton={false}` and a custom "×" close icon.
  - `ImageLightbox`: 0.75, blur 4, no close button.
  - The CanvasEditPage confirm: defaults.
- **Status badges:** `StatusChip` (token-driven, unused) exists alongside plain Mantine `Badge` + `statusColors` on every screen.
- **Cards:**
  - `Card withBorder`: Content, Approved, Assets, the Dashboard results, VersionCard.
  - `Paper withBorder` used as a card or section: every page.
  - `Alert variant="light" color="gray"` used as list cards: "Previously Submitted Own Topics" (`Dashboard.tsx:362`).
- **"Go to source" link:** a compact light gray `Button` "Source" with `window.open` in `Topics.tsx:421` (and "Go to source" in its modal), versus an `Anchor` "Source" with an external icon in `Dashboard.tsx:291-300`.
- **Copy caption:** the same CopyButton + ActionIcon block in `ContentPostDetail.tsx:808-816` and `Approved.tsx:191-205`.
- **Hashtag rendering:** the same `<Text size="xs" c="blue" fw={500}>` loop in `LinkedInPostPreview.tsx:136-140` and `Approved.tsx:170-174`.
- **Image frames:**
  - `backgroundColor: var(--mantine-color-dark-6)` boxes in `LinkedInPostPreview.tsx:159` (220 px) and `Approved.tsx:138` (200 px).
  - `Assets.tsx:258` uses gray-light instead.
- **Score display:** a light violet Badge in the Topics table, a RingProgress (green ≥70 / yellow ≥40 / red) in the Topics modal (`Topics.tsx:519`), and not shown at all on the Dashboard.
- **Avatars:** a hand-built inline "D" circle (`LinkedInPostPreview.tsx:87-103`) versus Mantine `Avatar` (`AppLayout.tsx:85`).
- **Page headers:** the `<div><Title order={2}/><Text size="sm"/></div>` block is repeated in 8 pages. The subtitle is `c="dimmed"` in Dashboard, Topics, Assets, Sources, Approvals and Admin, but not in Content (`Content.tsx:86`) or Approved (`Approved.tsx:79`).
- **Primary buttons in mixed colours:**
  - Violet filled is the main action almost everywhere.
  - "Use this image" (`ImageInpaintEditor.tsx:703`) and "Approve" (`Approvals.tsx`) are green filled.
  - "Reject" is a default-variant button with `color="red"`, so it renders neutral.
  - The toast action "View in Content" is `variant="white" color="dark"`.

---

## 9. Styling system

**How the counts were made.** Every count in this section comes from a read-only scan of `src/**/*.{tsx,ts,css}` with these regexes:

| Tally | Regex |
|---|---|
| Colour literals | `#[0-9a-fA-F]{3,8}\b`, `rgba?\([^)]*\)`, `hsla?\([^)]*\)` |
| Inline styles | `style=\{\{` |
| Mantine Styles API | `styles=\{\{` |
| Mantine colour props | `\bcolor="…"`, `\bc="…"`, `\bbg="…"` |
| Colour keys in objects | `color:\s*"…"` |
| Size props | `size="(xs\|sm\|md\|lg\|xl)"` |
| Font weights | `fw=` |
| Radii | `radius=` |
| Shadows | `shadow="…"` |
| Literal spacing props | `(p\|m\|…\|gap\|w\|maw…)=\{number\}` |
| Tabler icon sizes | `<Icon[A-Z]…size=\{N\}` |

### Methods used and rough share

These are occurrence counts, not exact proportions.

| Method | Coverage |
|---|---|
| Mantine UI kit (components and props) | Most of the UI: almost every element is a Mantine component styled through props |
| Mantine theme (`createTheme` in `src/main.tsx`) | Global defaults (primary colour, radius, font) plus overrides for Card, Paper, AppShell and Input |
| Global CSS | `src/index.css` (9 lines) and `src/tokens.css` (variables plus 2 utility classes; `.ui-tabular` is used 19 times, `.ui-eyebrow` 0 times) |
| Inline `style={{}}` | 54 occurrences in 16 files |
| Mantine `styles={{}}` (Styles API objects) | 4 occurrences: `EmptyState.tsx`, `NeedsAttention.tsx`, `StatusChip.tsx`, `ContentPostDetail.tsx` |
| CSS modules | None |
| Plain CSS per component | None |
| Tailwind | None |
| CSS-in-JS library | None |

### Global CSS files

**`src/index.css`** (9 lines, full):

```css
html,
body,
#root {
  height: 100%;
}

body {
  margin: 0;
}
```

**`src/tokens.css`** is 155 lines; the first 150 are below. Lines 151–155 finish the `.ui-eyebrow` rule: 10px, weight 700, uppercase, letter-spacing 0.08em, colour `var(--text-tertiary)`.

```css
/*
 * Semantic UI tokens for this app, named per the calm-dashboard-ui skill
 * (.claude/skills/ui-design/SKILL.md, sections 2 and 4).
 *
 * This app already runs on Mantine, which generates its own CSS variables
 * (--mantine-color-*, --mantine-radius-*, --mantine-shadow-*) and already
 * re-declares the scheme-aware ones under
 * [data-mantine-color-scheme='light'|'dark']. So these tokens are aliases
 * onto Mantine's variables wherever one already exists for the right
 * meaning - that gets dark-mode correctness for free, keeps Mantine's
 * primaryColor ('violet') as the single source of the brand colour, and
 * means no new colour literal is introduced here (nothing for the colour
 * linter to flag).
 *
 * Only a few tokens have no Mantine equivalent (surface-page/-subtle/
 * -hover/-field, and the 999px pill radius) - those get real light/dark
 * values below, picked from Mantine's own gray/dark palette scales so they
 * still sit inside Mantine's existing colour system.
 */

:root {
  /* Surfaces - no direct Mantine equivalent, so these use Mantine's own
     gray scale (light) / dark scale (dark, overridden below), except
     --surface-page which uses the skill's literal --palette-cool-100
     value per explicit direction (colour linter only flags literals
     outside tokens.css, so this is fine here). */
  --surface-page: #f3f4f6;
  --surface-subtle: var(--mantine-color-gray-1);
  --surface-hover: var(--mantine-color-gray-0);
  --surface-field: var(--mantine-color-gray-1);

  /* Surfaces with a Mantine semantic equivalent already. */
  --surface-raised: var(--mantine-color-body);

  /* Text */
  --text-primary: var(--mantine-color-text);
  --text-secondary: var(--mantine-color-dimmed);
  --text-tertiary: var(--mantine-color-dimmed);
  --text-on-accent: var(--mantine-primary-color-contrast);

  /* Borders & focus */
  --border-default: var(--mantine-color-default-border);
  --border-strong: var(--mantine-color-gray-5);
  --border-focus: var(--mantine-primary-color-filled);

  /* Action - follows whatever Mantine's primaryColor is (violet today);
     changing primaryColor in the theme changes these automatically. */
  --action-primary: var(--mantine-primary-color-filled);
  --action-primary-strong: var(--mantine-primary-color-filled-hover);
  --action-primary-soft: var(--mantine-primary-color-light);

  /* Status - warning uses Mantine's orange scale to match the orange
     Alert this app already uses for missing_info/validation messages
     (see ContentPostDetail.tsx), rather than introducing a new hue.

     Text colours are measured for >=4.5:1 contrast against each tone's
     -bg below (verified with a headless-browser WCAG check, not just
     eyeballed). Mantine's own "-text" variant isn't dark enough against
     these tinted light-mode backgrounds even at its darkest shade (9),
     so success/warning/danger use one-off literal shades darker than
     green-9/orange-9/red-9 here; info/neutral reach 4.5:1 just by using
     shade 9 instead of the default "-text" shade. All of this is
     light-mode only - re-overridden back to Mantine's own "-text" aliases
     under the dark block below, where the defaults already clear 4.5:1
     with margin to spare. */
  --status-success-solid: var(--mantine-color-green-filled);
  --status-success-text: #267b37;
  --status-success-bg: var(--mantine-color-green-light);
  --status-success-border: var(--mantine-color-green-outline);

  --status-warning-solid: var(--mantine-color-orange-filled);
  --status-warning-text: #bc3e0d;
  --status-warning-bg: var(--mantine-color-orange-light);
  --status-warning-border: var(--mantine-color-orange-outline);

  --status-danger-solid: var(--mantine-color-red-filled);
  --status-danger-text: #c72929;
  --status-danger-bg: var(--mantine-color-red-light);
  --status-danger-border: var(--mantine-color-red-outline);

  --status-info-solid: var(--mantine-color-blue-filled);
  --status-info-text: var(--mantine-color-blue-9);
  --status-info-bg: var(--mantine-color-blue-light);
  --status-info-border: var(--mantine-color-blue-outline);

  --status-neutral-solid: var(--mantine-color-gray-filled);
  --status-neutral-text: var(--mantine-color-gray-9);
  --status-neutral-bg: var(--mantine-color-gray-light);
  --status-neutral-border: var(--mantine-color-gray-outline);

  /* Elevation - skill section 7: cards use a hairline ring (a very low-
     alpha black box-shadow) instead of a solid border, plus a soft
     drop shadow. These are shadow literals, which the skill's own
     colour-linter explicitly exempts (box-shadow/text-shadow/drop-shadow
     values), so they're fine here even though they're not Mantine
     variables - re-declared under dark mode below with a lighter-alpha
     ring so it stays visible against a dark background. */
  --elevation-card: 0 1px 2px 0 #0000000a, 0 0 0 1px #0000000a;
  --elevation-card-hover: 0 1px 2px 0 #0000000a, 0 4px 14px 0 #0000000d, 0 0 0 1px #0000000f;
  --elevation-popover: 0 1px 1px 0 #0000000a, 0 4px 4px 0 #00000005, 0 12px 32px 0 #0000001f;
  --elevation-modal: 0 1px 1px 0 #0000000a, 0 4px 4px 0 #00000005, 0 24px 80px 0 #00000026;

  /* Radius - Mantine has no literal "pill" radius; 999px is a shape
     constant, not a colour, so it's fine to hardcode. */
  --ui-radius-sm: var(--mantine-radius-sm);
  --ui-radius-md: var(--mantine-radius-md);
  --ui-radius-lg: var(--mantine-radius-lg);
  --ui-radius-pill: 999px;

  /* Control heights (skill section 4/6): Mantine's default (unset `size`)
     button height is already 36px (--button-height-sm), matching the
     skill exactly - no override needed. The 40px input height (the skill
     wants inputs taller than buttons so a row of fields lines up) is set
     in main.tsx via the Input theme component's vars resolver, not here -
     see the comment there for why a plain :root variable can't do it. */
}

[data-mantine-color-scheme='dark'] {
  --surface-page: var(--mantine-color-dark-9);
  --surface-subtle: var(--mantine-color-dark-6);
  --surface-hover: var(--mantine-color-dark-6);
  --surface-field: var(--mantine-color-dark-5);
  --border-strong: var(--mantine-color-dark-3);

  /* Dark mode's own "-text" shades already clear 4.5:1 against the -bg
     tones below with margin to spare (measured 5.28-12.46:1), so the
     light-mode-only literal/shade-9 overrides above are undone here. */
  --status-success-text: var(--mantine-color-green-text);
  --status-warning-text: var(--mantine-color-orange-text);
  --status-danger-text: var(--mantine-color-red-text);
  --status-info-text: var(--mantine-color-blue-text);
  --status-neutral-text: var(--mantine-color-gray-text);

  --elevation-card: 0 1px 2px 0 #00000033, 0 0 0 1px #ffffff14;
  --elevation-card-hover: 0 1px 2px 0 #00000033, 0 4px 14px 0 #00000040, 0 0 0 1px #ffffff1f;
  --elevation-popover: 0 1px 1px 0 #00000033, 0 4px 4px 0 #00000026, 0 12px 32px 0 #00000059;
  --elevation-modal: 0 1px 1px 0 #00000033, 0 4px 4px 0 #00000026, 0 24px 80px 0 #0000006b;
}

/* Tabular numbers on figures only (skill section 3): table cells with
   numbers, scores/counts, charCount, dates/timestamps and count badges.
   Applied via this class at each figure's call site - never globally, so
   prose, captions and the LinkedIn preview are unaffected. */
.ui-tabular {
  font-variant-numeric: tabular-nums;
}

/* Utility classes shared across components (no colour, so no linter concern). */
.ui-eyebrow {
```

### Theme (`src/main.tsx`), verbatim

```ts
const theme = createTheme({
  primaryColor: 'violet',
  defaultRadius: 'md',
  fontFamily: 'system-ui, Segoe UI, Roboto, sans-serif',
  components: {
    Card: Card.extend({
      defaultProps: { radius: 'lg' },
      styles: {
        root: { boxShadow: 'var(--elevation-card)' },
      },
    }),
    // Paper withBorder is this app's dominant panel/card pattern (Card is
    // rarely used directly), so the hairline-ring treatment from skill
    // section 7 has to live here too, not just on Card. Scoped to
    // withBorder-without-an-explicit-shadow so call sites that already pass
    // their own `shadow` (the sign-in card, the floating selection toolbar)
    // keep their own elevation untouched for now.
    Paper: Paper.extend({
      styles: (_theme, props) =>
        props.withBorder && props.shadow === undefined
          ? { root: { boxShadow: 'var(--elevation-card)', borderColor: 'transparent' } }
          : {},
    }),
    AppShell: AppShell.extend({
      styles: {
        main: { backgroundColor: 'var(--surface-page)' },
      },
    }),
    // Every TextInput/Select/NumberInput/PasswordInput/Textarea/
    // DatePickerInput renders through this shared Input component (its
    // __staticSelector just changes which extra theme key also gets
    // consulted), so this is the one place that reaches all of them.
    // tokens.css's own --input-height-sm can't do this: Mantine's Input.css
    // re-declares that variable directly on the input's own wrapper
    // element, which beats a :root-level value for the same property
    // regardless of source order - only a vars resolver here (applied as
    // this element's own inline style) can out-rank it. Scoped to the
    // default size only, matching the skill's "40px text fields/selects".
    Input: Input.extend({
      vars: (_theme, props) =>
        props.size === undefined || props.size === 'sm'
          ? { wrapper: { '--input-height': '40px' } }
          : { wrapper: {} },
    }),
  },
})
```

**Tailwind config:** None.

**Which tokens are actually used** (searched `.ts`/`.tsx` for `var\(--[a-z0-9-]+\)`):

- **Used by components:**
  - `--surface-subtle` ×6, `--border-default` ×4, `--surface-page` ×1.
  - `--elevation-card` ×2, both in `main.tsx`.
  - `--text-tertiary` ×1.
  - Every `--status-*-{text,bg,border}` once each, all in `StatusChip.tsx`, which is itself unused.
  - `NeedsAttention.tsx` builds `--status-${tone}-*` variable names dynamically.
- **Defined but never used** in `.ts`/`.tsx`:
  - `--surface-hover`, `--surface-field`, `--surface-raised`
  - `--text-primary`, `--text-secondary`, `--text-on-accent`
  - `--border-strong`, `--border-focus`
  - `--action-primary*`
  - `--elevation-card-hover`, `--elevation-popover`, `--elevation-modal`
  - `--ui-radius-*`
  - the `.ui-eyebrow` class
- **Raw Mantine variables used directly in components:**
  - `--mantine-color-violet-6` ×5, `-violet-5` ×3, `-violet-light` ×2, `-violet-7` ×2, `-violet-9` ×1
  - `-gray-light` ×2, `-dark-6` ×2, `-dark-4` ×2, `-blue-6` ×2
  - `--mantine-radius-lg` ×2
  - ×1 each: `-green-light`, `-grape-6`, `-dimmed`, `--mantine-primary-color-light`

### Hardcoded values

**Colour literals per file** (hex, rgb[a] or hsl[a] matches). Only 5 files have any:

| File | Count |
|---|---|
| `src/tokens.css` | 26 |
| `src/assets/vite.svg` | 19 (unused asset) |
| `src/components/ImageInpaintEditor.tsx` | 7 |
| `src/components/LayerEditor.tsx` | 2 |
| `src/assets/react.svg` | 1 (unused asset) |

**Every distinct colour in code** (SVG assets excluded):

| Value | Count | Where |
|---|---|---|
| `#0000000a` | 5 | tokens.css elevation |
| `#00000033` | 4 | tokens.css dark elevation |
| `#00000026` | 3 | tokens.css elevation |
| `#ffffff` | 3 | ImageInpaintEditor.tsx:229, 234 (canvas strokes), 370 (mask fill) |
| `#00000005` | 2 | tokens.css |
| `#f3f4f6` | 1 | tokens.css `--surface-page` |
| `#267b37` | 1 | tokens.css |
| `#bc3e0d` | 1 | tokens.css |
| `#c72929` | 1 | tokens.css |
| `#0000000d` | 1 | tokens.css |
| `#0000000f` | 1 | tokens.css |
| `#0000001f` | 1 | tokens.css |
| `#00000040` | 1 | tokens.css |
| `#00000059` | 1 | tokens.css |
| `#0000006b` | 1 | tokens.css |
| `#ffffff14` | 1 | tokens.css |
| `#ffffff1f` | 1 | tokens.css |
| `rgba(124, 58, 237, 0.45)` | 1 | ImageInpaintEditor.tsx:78 (`STROKE_COLOR`) |
| `rgba(124, 58, 237, 0.9)` | 1 | ImageInpaintEditor.tsx:235 |
| `rgba(0,0,0,0.45)` | 1 | ImageInpaintEditor.tsx:494 |
| `rgba(0,0,0,0.55)` | 1 | ImageInpaintEditor.tsx:513 |
| `rgba(124,58,237,0.5)` | 1 | LayerEditor.tsx:203 |
| `#1a1a2e` | 1 | LayerEditor.tsx:224 |

**Named CSS colours in style objects:**
- `"white"` ×4:
  - `2px solid white` borders at ImageInpaintEditor.tsx:524 and LayerEditor.tsx:269;
  - `color: "white"` at LinkedInPostPreview.tsx:93 and Topics.tsx:466.
- `"transparent"` ×2: LayerEditor.tsx:312 and main.tsx:34.

**Colours inside the unused SVG assets:**
- `vite.svg`: `#8900ff` ×12, `#eee6ff` ×3, `#000` ×2, `#00c2ff` ×2, `#fff`, `#9135ff`.
- `react.svg`: `#00D8FF`.

**Mantine named colours passed as props:**
- `color="…"`: violet 25, gray 19, red 14, `var(--mantine-color-violet-6)` 4, gray.0 4, green 3, dark 2, blue 1, orange 1, grape 1.
- `c="…"`: dimmed 43, white 3, blue 3, violet 1.
- `color:` inside objects (mostly notifications): red 28, green 11, yellow 8, gray 5, white 2, blue 1, violet 1.
- `bg="…"`: `var(--surface-subtle)` 2.

**Font sizes:**
- Mantine `size=` across all components: sm 90, xs 64, lg 5, md 3.
- On `<Text>` alone: sm 59, xs 32, md 2, lg 2.
- `<Title order=…>`: 2 ×9, 4 ×7, 3 ×2.
- Inline `fontSize`:
  - 12 ×2 and 14 ×1, in LinkedInPostPreview.tsx;
  - `clamp(10px, 3.2cqw, 40px)` ×1, in LayerEditor.tsx:228.
- CSS: `10px` ×1, in `.ui-eyebrow` (unused).

**Font weights:**
- `fw=`: 500 ×15, 700 ×12, 600 ×9, 800 ×1 (Approved.tsx).
- Inline `fontWeight`: 600 ×3 (LinkedInPostPreview), 700 ×2.
- CSS: 700 ×1 (`.ui-eyebrow`).

**Border radii:**
- `radius=`: md ×31, xl ×8, sm ×2, lg ×1, `{8}` ×1 (LinkedInPostPreview).
- Inline `borderRadius`:
  - 8 ×3, 6 ×2, `"50%"` ×2, 4 ×1;
  - `var(--mantine-radius-lg) var(--mantine-radius-lg) 0 0` ×1, in Topics.tsx;
  - one passed through as a prop, in ImageTextPlaceholder.tsx.
- Theme: `defaultRadius: 'md'`, Card defaults to `lg`, and `--ui-radius-pill: 999px` is unused.

**Box shadows:**
- Theme: `var(--elevation-card)` on Card, and on `Paper withBorder` when it has no explicit shadow.
- `shadow=` props: md ×3 (the NotificationBell Menu, the AppLayout Menu and the Login Paper), lg ×1 (the Topics floating Paper).
- The four elevation tokens defined in tokens.css (above).

**Spacing.** The Mantine scale keys are used 100+ times (`p="lg"` ×18, `mb="md"` ×11, `gap="lg"` ×10, …). These literal values are off Mantine's spacing scale (xs 10, sm 12, md 16, lg 20, xl 32):
- `gap={6}` ×23, `gap={4}` ×16, `gap={8}` ×8, `gap={2}` ×3, `gap={0}` ×3.
- `mt={4}` ×6, `mt={8}` ×5, `mt={6}` ×4, `mt={2}` ×1.
- `mb={8}` ×5, `mb={4}` ×4, `mb={6}` ×3.
- `p={6}`, `p={0}`, `p={30}` (Login), `py={40}` (EmptyState), `pb={0}`, `spacing={2}`.
- Inline: `padding: 8`, `padding: 12`, `gap: 8`, `gap: 4`, `marginTop: 4` ×2, `marginLeft: 4`.

**Literal widths and heights:**
- `maw={1200}` ×9, one per page.
- Other `maw`: 520, 480 ×2, 420, 360 ×2, 320 ×2, 220.
- `w`: 360, 320 ×2, 280, 260, 240, 220, 200 ×2, 170, 160 ×3, 140, 36, 32.
- `h`: 220, 200, 110, 32.

### Inline styles

54 `style={{` occurrences across 16 files:

| File | Count |
|---|---|
| `components/LayerEditor.tsx` | 9 |
| `components/LinkedInPostPreview.tsx` | 9 |
| `components/ImageInpaintEditor.tsx` | 8 |
| `pages/CanvasEditPage.tsx` | 5 |
| `pages/ContentPostDetail.tsx` | 5 |
| `pages/Approved.tsx` | 4 |
| `pages/Topics.tsx` | 4 |
| `components/NotificationBell.tsx` | 2 |
| 8 other files | 1 each |

### Fonts

- **App font:** `fontFamily: 'system-ui, Segoe UI, Roboto, sans-serif'` in the theme (`src/main.tsx:17`).
  - Nothing is loaded: there's no Google Fonts link in `index.html`, no `@font-face` and no `@fontsource` package.
  - Weights come from the system font.
- **Layer editor text overlay:** `LayerEditor.tsx:225-226` sets an inline `fontFamily: "Inter, -apple-system, 'Segoe UI', Roboto, sans-serif"`. Inter is never loaded, so it falls back to a system font.

### Icons

- **Library:** `@tabler/icons-react` 3.52.0.
- **Literal sizes on Tabler icons:** 16 ×41, 14 ×31, 18 ×9, 12 ×7, and 10, 20, 22, 26, 28 ×1 each.
- **Sizes passed to dynamic `<Icon size>`:** 12 ×3, 18 ×1, 22 ×1.

### Dark mode

Yes:
- `MantineProvider defaultColorScheme="auto"` (`src/main.tsx:63`).
- A header toggle calls `toggleColorScheme()` (`src/layout/AppLayout.tsx:48, 74-77`).
- Dark overrides live in `tokens.css:118-138`.
- The choice is persisted by Mantine's default colour-scheme manager; nothing is configured explicitly.

### Breakpoints and media queries

- No custom breakpoints in the theme, so Mantine's defaults apply.
- No `@media` rules in `src/` CSS; the only one is inside the unused `assets/vite.svg`. `useMediaQuery` is never used.
- **Responsive handling that exists:**
  - AppShell navbar `breakpoint: "sm"`, with a Burger `hiddenFrom="sm"` and the user name `visibleFrom="sm"` (`AppLayout.tsx`).
  - SimpleGrid column counts:
    - `{ base: 1, sm: 2, lg: 3 }` ×6 (Approved, Content, Dashboard);
    - `{ base: 1, sm: 2, lg: 4 }` ×2 (Assets);
    - `{ base: 1, md: 3 }` (ContentPostDetail);
    - a conditional `md` value (ContentPostDetail).
  - `Table.ScrollContainer minWidth`: 900 (Topics, Approvals) and 600 (Sources).
- **Screens with no responsive handling:**
  - `pages/Admin.tsx`: the table has no ScrollContainer.
  - `pages/CanvasEditPage.tsx`, `components/ImageInpaintEditor.tsx`, `components/LayerEditor.tsx`: fixed tool panels, `w={360}` and `w={320}`.
  - `pages/Login.tsx`: a single `Container size={420}`.

### Transitions and animations

- One explicit transition: Mantine `<Transition transition="slide-up">` on the Topics floating selection toolbar (`Topics.tsx:602-628`).
- Everything else is Mantine's built-in motion: Modal, Menu, Popover, Notifications, Accordion and Tooltip.
- No CSS `transition`, `animation` or `@keyframes` anywhere in `src/`.

---

## 10. App shell and navigation

### Shell (`src/layout/AppLayout.tsx`)

Mantine `AppShell` with `header={{ height: 60 }}`, `navbar={{ width: 240, breakpoint: "sm", collapsed: { mobile: !opened } }}` and `padding="lg"`. The main area's background is `var(--surface-page)`: `#f3f4f6` in light mode, `--mantine-color-dark-9` in dark. It's set through the theme in `src/main.tsx` and the token in `src/tokens.css`.

### Header, left to right

- A `Burger`, below `sm` only.
- `IconSparkles` (22 px, violet-6).
- "Marketing Agent" (weight 700, size lg).
- A light violet Badge "Dynatech".
- On the right:
  - the theme-toggle ActionIcon (`aria-label="Toggle color scheme"`, sun or moon icon);
  - `NotificationBell`;
  - the account menu.

### Sidebar

- `NavLink`s with `variant="filled"`, 18 px icons and `mb={4}`.
- The active item is an exact match (`location.pathname === item.to`), so `/content/posts/:id` highlights nothing.
- On mobile, clicking a nav item doesn't close the burger menu.

### Page headers

- **Most pages:** `Title order={2}` plus a size-sm description.
- **ContentPostDetail:** a back ActionIcon, then `Title order={3}` (the topic name), then an xs dimmed caption.
- **CanvasEditPage:** its own header row with `Title order={4}` "Edit image", the line "Post #{id} · {platform} · version {n}", and "Close window".

### Content width and padding

- Every in-shell page wraps its content in `Stack gap="lg" maw={1200} mx="auto"`: Admin, Approvals, Approved, Assets, Content, ContentPostDetail, Dashboard, Sources, Topics.
- Login uses `Container size={420}`.
- CanvasEditPage is a full-window `Box h="100vh"` outside the shell.

### Navigation items (`AppLayout.tsx:32-41`)

| Label | Path | Roles that see it |
|---|---|---|
| Research Agent | `/` | all |
| Topics | `/topics` | all |
| Content | `/content` | all |
| Approved | `/approved` | all |
| Approvals | `/approvals` | `marketing_head`, `admin` |
| Brand Assets | `/assets` | all |
| Sources | `/sources` | all |
| Security Roles | `/admin` | `admin` |

The two restricted routes are also guarded by `ProtectedRoute roles={…}` in `App.tsx`, which redirects anyone else to `/`.

### Signed-in user, account menu and sign-out

- **Menu target:** a `Group` (a plain div) holding an `Avatar` with the first initial of `user.name`, and `user.name` itself, hidden below `sm`.
- **Dropdown:**
  - `Menu.Label` with the user's email;
  - `Menu.Item` "Role: {user.role}", showing the raw value (e.g. `marketing_head`); clicking it does nothing;
  - a divider;
  - a red "Sign out" item, which removes the `marketing_agent_token` localStorage key (`AuthContext.tsx:44-48`).

---

## 11. Feedback and states

- **Toast system:** `@mantine/notifications`, mounted once as `<Notifications position="top-right" />` (`src/main.tsx:64`).
  - 51 `notifications.show` and 14 `notifications.update` calls across 13 files. The heaviest users are ContentPostDetail (20), Assets (9), GenerateContentModal (6) and Dashboard (6).
  - The persistent "loading" toast pattern (`id` + `loading: true, autoClose: false, withCloseButton: false`, then `update`) is used 8 times: `GenerateContentModal.tsx:77, 93, 138`; `ContentPostDetail.tsx:297, 336, 386, 442`; `Dashboard.tsx:85`.
- **Error boundary:** None. There's no `ErrorBoundary` or `componentDidCatch` in `src/`.
- **Global loading indicator:** only `ProtectedRoute`'s `<div className="centered-page">Loading...</div>` while `/auth/me` resolves. There's no top-bar progress indicator.
- **Spinners vs skeletons:**
  - Skeletons on 9 pages (Admin, Approvals, Approved, Assets, Content, ContentPostDetail, Dashboard, Sources, Topics), sized roughly like the cards or rows they replace.
  - One `<Loader>`, over the canvas (`ImageInpaintEditor.tsx:497`).
  - 17 button or ActionIcon spinners via `loading={…}`.
- **Background refresh:** silent polling in NotificationBell (20 s), Approvals (15 s), Approved (20 s) and ContentPostDetail (20 s). Silent refreshes skip the skeleton and the error toasts.
- **Empty-state patterns:** see section 8 (five different treatments).

### How API errors become messages

The main error-handling code, `src/api.ts:7-39`, verbatim:

```ts
export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null,
): Promise<T> {
  const headers: Record<string, string> = {
    ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const res = await fetch(`${API_BASE_URL}${path}`, { ...options, headers });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail ? JSON.stringify(body.detail) : detail;
    } catch {
      // response wasn't JSON - fall back to statusText
    }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}
```

How these errors reach the user:
- Every caller does `err instanceof ApiError ? err.message : "<fallback text>"` and shows the result in a red toast. Login shows it in an Alert titled "Sign-in failed".
- Because `detail` goes through `JSON.stringify`, string errors appear wrapped in literal double quotes, e.g. `"This version already has a pending approval request."`. FastAPI 422 validation errors appear as raw JSON arrays.
- There's no global 401 handling. An expired token is cleared only when the app loads (`AuthContext.tsx:21-35`). Mid-session, every call just toasts the backend's message.

---

## 12. Accessibility

### Focus styles

- No CSS rule or style prop removes outlines: there's no `outline: none` or `outline: 0` in `src/`. Mantine's default focus ring applies.
- `VersionCard` sets `outlineOffset: 2` (`ContentPostDetail.tsx:717`).
- `LayerEditor.tsx:203` uses `outline` to show which layer is selected, not for focus.

### ARIA on custom controls

- **17 `aria-label`s** across 8 files: ContentPostDetail 8, Topics 2, Approved 2, and one each in LinkedInPostPreview, NotificationBell, AppLayout, Assets and Content.
- **1 `aria-live="polite"` region:** `ContentPostDetail.tsx:522`, in a VisuallyHidden element. It announces load, submit, regenerate, delete and edit results.
- **2 `role`s:**
  - `role="button"` on the preview image box (`LinkedInPostPreview.tsx:163`);
  - `role="group"` on VersionCard (`ContentPostDetail.tsx:714`).
- **2 `tabIndex={0}` and 2 `onKeyDown` handlers**, on those same two elements.

### Labels on inputs

11 controls have no programmatic label:
- `Topics.tsx:235` — the date-mode SegmentedControl.
- `Topics.tsx:246` and `:256` — the DatePickerInputs. The nearby "Date created" text isn't linked to them.
- `Topics.tsx:311` — the select-all Checkbox.
- `Content.tsx:93` — the status SegmentedControl.
- `ContentPostDetail.tsx:550` — the Desktop/Mobile SegmentedControl.
- `Admin.tsx:106` — the role Select on each row.
- `ImageInpaintEditor.tsx:571` and `:592` — the two SegmentedControls.
- `ImageInpaintEditor.tsx:588` and `:624` — the two Sliders. The text above each isn't linked.

### Icon-only buttons without an aria-label

7 in total:
- `Topics.tsx:483` — the custom modal close, which renders "×".
- `LayerEditor.tsx:248` — delete-layer, with no label and no title.
- `LayerEditor.tsx:324`, `:336` and `:348` — `title` only: "Bring forward", "Send backward", "Delete".
- `ImageInpaintEditor.tsx:540` — `title="Discard all"` only.
- `AppLayout.tsx:60` — the `Burger`.

### Clickable elements with no role or keyboard handling

- `Approved.tsx:136` — the image box that opens the lightbox.
- `ImageInpaintEditor.tsx:519` — the variation thumbnails (`title` only).
- `NotificationBell.tsx:101` — notification rows, which are `Box`es rather than `Menu.Item`s.
- `LayerEditor.tsx:304` — layer list rows.
- `LayerEditor.tsx:212` — the layers themselves; drag and resize are pointer-only.
- `AppLayout.tsx:84` — the account menu target, a `Group` that can't take focus.

### Keyboard handling in dialogs and menus

- **Mantine Modals:** the five Modals get focus trapping and Esc from the library.
- **Topics modal:** uses `withCloseButton={false}` and relies on the unlabelled custom close.
- **ImageLightbox:** has no close button; it closes only with Esc or an overlay click.
- **Popovers** (Content, ContentPostDetail, Assets, Approvals): Mantine defaults, with no `trapFocus` set.
- **VersionCard:** ArrowLeft and ArrowRight move between versions, and Enter calls `onChoose` (`ContentPostDetail.tsx:693-704`). Enter does this even when the button is disabled (pending or chosen), which can send a duplicate request that the backend rejects with a 400.
- **Canvas:** no keyboard support for drawing, selecting, moving or resizing.

### Alt text

7 images in total:
- `LinkedInPostPreview.tsx:173` — `alt={imageText}`.
- `Approved.tsx:141` — `alt={item.image_text}`.
- `ImageLightbox.tsx:21` — `alt="Full size"`.
- `Assets.tsx:262` (Mantine `Image`) — `alt={a.name}`.
- **No alt:** `ImageInpaintEditor.tsx:533`, `LayerEditor.tsx:193` and `LayerEditor.tsx:238`.

### Status shown by colour only

- **Colour is the only signal** on the Content cards' platform status badges (`Content.tsx:164-172`). The badge text is the platform name; only the outline colour shows the status.
- **Colour plus another cue:**
  - The Topics modal's RingProgress shows the number as well.
  - The VersionCard chosen tint comes with a "Chosen" badge.
  - Unread notifications are tinted and bold.
  - Topics' selected rows are tinted, and the checkbox is ticked.

### aria-live regions

One (`ContentPostDetail.tsx:522`). Whether Mantine notifications announce themselves to screen readers is unclear, because the library's internals weren't checked.

---

## 13. Hosting and security settings that affect the UI

- **staticwebapp.config.json or equivalent:** None. The repo (excluding `node_modules`, to depth 3) was searched for:
  - `staticwebapp.config.json`, `vercel.json`, `netlify.toml`, `web.config`, `nginx*.conf`;
  - `Dockerfile*`, `*.bicep`, `azure.yaml`, `_redirects`, `_headers`.
  
  There is no `.github/` folder either.
- **Routes / navigationFallback / headers:** None.
- **Content-Security-Policy:** None. There's no CSP meta tag in `frontend/index.html` and no server or preview config in `frontend/vite.config.ts`, so there is no font-src, style-src, img-src or connect-src.
- **Backend CORS:** `allow_origins=["*"]` (`backend/app/main.py:19`). This affects every API call from the UI.
- **How images are loaded:** there is no Blob storage.
  - **Storage:** `backend/app/storage.py:14-16, 59-70` saves files to local disk:
    - generated images under `backend/data/generated_images/`, named `uuid4().hex + .png`;
    - brand assets under `backend/data/assets/`.
    
    No Azure storage SDK is used; a search for `azure.storage`, `BlobServiceClient` and `generate_blob_sas` found nothing.
  - **Serving:**
    - generated images from `GET /content/images/{filename}` (`backend/app/routers/content.py:1676-1681`);
    - brand assets from `GET /assets/files/{filename}` (`backend/app/routers/assets.py:170-175`).
    
    Both return a `FileResponse` with no auth dependency.
  - **Signed URLs / expiry:** None. The URLs are permanent paths that need no authentication.
  - **Frontend:** `api.imageUrl(path)` returns `${API_BASE_URL}${path}` (`src/api.ts:679-681`). It feeds `<img>` and Mantine `<Image>` in:
    - Approved and Assets;
    - ContentPostDetail (through LinkedInPostPreview and the lightbox);
    - EditVersionModal;
    - CanvasEditPage, ImageInpaintEditor and LayerEditor.

---

## 14. Quality signals

### TODO / FIXME / HACK comments

None. A search of `frontend/src` for `TODO|FIXME|HACK|XXX` found nothing.

### Typecheck

`npx tsc -b --noEmit` was run in `frontend/` (the project uses `tsc -b`, per the build script): 0 errors, no output.

### Lint

`npm run lint` runs `"oxlint"`, which has no `--fix`. It reported 0 errors and 18 warnings:

| Rule | Count | Locations |
|---|---|---|
| `react(set-state-in-effect)` | 12 | `auth/AuthContext.tsx:23`, `components/EditVersionModal.tsx:44`, `components/NotificationBell.tsx:31`, `pages/Admin.tsx:40`, `pages/Approvals.tsx:50`, `pages/Approved.tsx:64`, `pages/Assets.tsx:71`, `pages/Content.tsx:61`, `pages/ContentPostDetail.tsx:206`, `pages/Sources.tsx:55`, `pages/Topics.tsx:96`, `pages/Topics.tsx:101` |
| `react(only-export-components)` | 3 | `auth/AuthContext.tsx:57`, `components/LinkedInPostPreview.tsx:9`, `components/LinkedInPostPreview.tsx:50` |
| `react(purity)` | 2 | `pages/Topics.tsx:252`, `pages/Topics.tsx:263` (`Date` called during render) |
| `react(refs)` | 1 | `components/ImageInpaintEditor.tsx:450` (ref read during render) |

### Components and files that look unused

- **Components:** `src/components/StatusChip.tsx` is never imported.
- **Assets:**
  - `src/assets/hero.png`, `src/assets/react.svg` and `src/assets/vite.svg` are never imported.
  - `public/icons.svg` isn't referenced in `index.html` or `src/`. Something could still request it by URL; no reference was found.
- **`src/api.ts`:** `getTodaysTopics` is exported but never called. The other 36 exported functions are all used.
- **CSS:**
  - In `src/tokens.css`, `.ui-eyebrow` is defined but never used.
  - The opposite case: the class `centered-page` is used (`src/auth/ProtectedRoute.tsx:8`) but defined in no CSS file.
  - The unused CSS variables are listed in section 9.
- **Packages:**
  - `@mantine/form` is a dependency but is never imported.
  - `dayjs` is never imported directly; it is a peer of `@mantine/dates`.
- **Docs:** `frontend/README.md` is still the stock Vite template.

---

## 15. Observations (opinions)

### The 10 biggest UI/UX problems

1. **Error messages are unreadable.**
   - *Where:* every screen; `src/api.ts:28-33`.
   - *Why it hurts:* errors arrive as `JSON.stringify(detail)`. Users see text wrapped in quotes, and validation failures appear as raw JSON arrays such as `[{"loc":…}]`. A user who hits a problem can't tell what to do next.
2. **The approval loop gives the requester no feedback.**
   - *Where:* `src/pages/Approvals.tsx`, `src/pages/ContentPostDetail.tsx`, `backend/app/routers/content.py`.
   - *Why it hurts:*
     - The rejection reason is stored but never shown.
     - The requester isn't notified on approve or reject.
     - A rejected version quietly turns back into "Choose this version".
     - The Approvals table has no link to the post, so a reviewer approves from a one-line caption without seeing the image or the full text.
3. **Topics opens to an empty list most of the time.**
   - *Where:* `src/pages/Topics.tsx:66-68`.
   - *Why it hurts:* the date filter defaults to today in IST, so on any day without a research run the page says "No topics match these filters" even though hundreds of topics exist.
4. **Wrong URLs and render errors give a blank page.**
   - *Where:* `src/App.tsx`.
   - *Why it hurts:* there's no catch-all route and no error boundary, so a mistyped URL or a crash shows nothing — no navigation and no way back.
5. **Research results disappear and the score is hidden.**
   - *Where:* `src/pages/Dashboard.tsx`.
   - *Why it hurts:*
     - A run's results live only in component state, so navigating away or refreshing loses them. `getTodaysTopics` exists but is never used.
     - The score — the Research Agent's main output — isn't shown on the result cards.
     - An empty run renders nothing at all.
6. **The Content list hides drafts and mixes up its states.**
   - *Where:* `src/pages/Content.tsx`.
   - *Why it hurts:*
     - New posts are "Drafting", but the filter has no Drafting option.
     - The empty message reads "No posts yet." even when the filter simply matches nothing.
     - The platform status is shown by badge colour alone.
     - There's no pagination or polling.
7. **The version card is overloaded and its keyboard shortcut misfires.**
   - *Where:* `src/pages/ContentPostDetail.tsx` (VersionCard).
   - *Why it hurts:*
     - The main decision button is size xs.
     - There are six icon-only actions in a row.
     - Most metadata is in xs text.
     - Enter triggers "Choose this version" even when the button is disabled, which sends duplicate requests.
     - Revoking an approved version has no confirmation.
8. **The same concept looks different on every screen.**
   - *Where:* `src/pages/Topics.tsx`, `src/pages/Dashboard.tsx`, `src/pages/Approvals.tsx`, `src/components/ImageInpaintEditor.tsx`.
   - *Why it hurts:*
     - The score is a violet badge in the Topics table, a red/yellow/green ring in the topic modal, and absent on the Dashboard.
     - The primary action is violet on most screens, green on Approve and "Use this image", and the Reject button renders neutral.
     - Users can't learn what a colour means.
9. **The canvas editor breaks on small screens and for keyboard users.**
   - *Where:* `src/pages/CanvasEditPage.tsx`, `src/components/ImageInpaintEditor.tsx`, `src/components/LayerEditor.tsx`.
   - *Why it hurts:*
     - The tool panels are fixed width and the window doesn't adapt to its size.
     - Two buttons compete as the main action ("Generate" and "Use this image").
     - Layers, thumbnails and delete controls have no keyboard access or labels.
     - The canvas border uses a dark-mode colour even in light mode.
10. **Role and session edges fail silently.**
    - *Where:* `src/auth/ProtectedRoute.tsx`, `src/layout/AppLayout.tsx`.
    - *Why it hurts:*
      - Opening a page your role can't see redirects to `/` with no explanation.
      - The account menu shows the raw role value ("Role: marketing_head").
      - The auth-loading state is unstyled "Loading..." text in the corner.
      - An expired session mid-use produces a toast on every action instead of sending you to sign in.

### What would make a full redesign hard

- **Lock-in to the Mantine UI kit.** Nearly every element is a Mantine component styled through props: around 150 `size=` props, 70+ `color=` and `c=` props, and theme overrides in `src/main.tsx`. Changing visual systems within Mantine is feasible. Leaving Mantine would mean rewriting every page.
- **Logic mixed into markup.** Pages are large single components that combine data fetching, polling, toasts, keyboard handling and layout. `ContentPostDetail.tsx` holds about 900 lines, and its local `VersionCard` takes 22 props. There's no data layer (no TanStack Query or equivalent). Each page repeats its own `useState` + `useEffect` + `setInterval` loading code, which is also the source of the 12 `set-state-in-effect` lint warnings.
- **The canvas editors bind UI and drawing logic together.** `ImageInpaintEditor.tsx` (about 700 lines) and `LayerEditor.tsx` keep tool state, pointer handling, canvas drawing and panel markup in one component each, so their panels can't be restyled without working inside drawing code.
- **Duplicated patterns with no shared component.** Each pattern below has to be found and changed in every place:
  - the page header (8 copies);
  - the delete/confirm popover (4);
  - empty states (5 treatments);
  - modal configurations (5);
  - copy-caption (2), hashtag rendering (2), image frames (3).
- **A design-token layer that's only partly adopted.** `tokens.css` defines a semantic layer, but most of it is unused (`StatusChip`, `--action-*`, the elevation and radius tokens). Components mix those tokens, raw `--mantine-color-*` variables and Mantine colour names, so there isn't one place to change a colour.
- **Hardcoded values in JS.** There are 54 inline `style={{}}` objects, concentrated in the canvas and the LinkedIn preview. Canvas colours are JS constants, spacing values are off-scale, and widths are fixed. Industry ("IT", repeated in 5 files), platform ("LinkedIn") and the preview's brand name ("Dynatech Consultancy") are hardcoded.
- **No safety net.** There are no unit or end-to-end tests: Playwright is only used as a screenshot script, and there is no Vitest. A redesign has no automated way to confirm that behaviour is unchanged.
- **One thing in its favour:** global CSS is tiny (`index.css` is 9 lines and only sets html/body height and margin), so there is no global CSS leaking into components to work around.

---

## Files read

### Frontend — config and root

- `frontend/package.json`
- `frontend/package-lock.json` (checked that it exists)
- `frontend/.oxlintrc.json`
- `frontend/README.md`
- `frontend/.env`, `frontend/.env.example` (variable names only; values redacted)
- `frontend/index.html`
- `frontend/vite.config.ts`
- `frontend/tsconfig.app.json`
- `frontend/scripts/ui-audit-screenshot.mjs` (env variable names)
- `frontend/node_modules/<pkg>/package.json` (version field only), for: react, react-dom, typescript, vite, react-router-dom, @mantine/core, @mantine/dates, @mantine/form, @mantine/hooks, @mantine/notifications, @tabler/icons-react, dayjs, playwright, oxlint, @vitejs/plugin-react

### Frontend — source

- `frontend/src/main.tsx`
- `frontend/src/App.tsx`
- `frontend/src/api.ts`
- `frontend/src/index.css`
- `frontend/src/tokens.css`
- `frontend/src/lib/statusColors.ts`
- `frontend/src/auth/AuthContext.tsx`
- `frontend/src/auth/ProtectedRoute.tsx`
- `frontend/src/layout/AppLayout.tsx`
- `frontend/src/components/EditVersionModal.tsx`
- `frontend/src/components/EmptyState.tsx`
- `frontend/src/components/GenerateContentModal.tsx`
- `frontend/src/components/ImageInpaintEditor.tsx`
- `frontend/src/components/ImageLightbox.tsx`
- `frontend/src/components/ImageTextPlaceholder.tsx`
- `frontend/src/components/LayerEditor.tsx`
- `frontend/src/components/LinkedInPostPreview.tsx`
- `frontend/src/components/NeedsAttention.tsx`
- `frontend/src/components/NotificationBell.tsx`
- `frontend/src/components/StatusChip.tsx`
- `frontend/src/pages/Admin.tsx`
- `frontend/src/pages/Approvals.tsx`
- `frontend/src/pages/Approved.tsx`
- `frontend/src/pages/Assets.tsx`
- `frontend/src/pages/CanvasEditPage.tsx`
- `frontend/src/pages/Content.tsx`
- `frontend/src/pages/ContentPostDetail.tsx`
- `frontend/src/pages/Dashboard.tsx`
- `frontend/src/pages/Login.tsx`
- `frontend/src/pages/Sources.tsx`
- `frontend/src/pages/Topics.tsx`
- every other file under `frontend/src/**/*.{tsx,ts,css}`, scanned by the counting script and by grep

### Backend (read only to confirm UI behaviour)

- `backend/app/main.py` (CORS)
- `backend/app/storage.py` (lines 1–70)
- `backend/app/db/models.py` (status fields)
- `backend/app/db/init_db.py` (platform seeds)
- `backend/app/routers/content.py` (`_recompute_status`, `_version_dict`, `_generate_for_topic`, the platform-enabled check, image serving)
- `backend/app/routers/assets.py` (file serving)
- `backend/app/routers/topics.py` (IST date filter)
- `backend/research_agent/cache.py` (IST constant)
- `backend/content_agent/llm_client.py` (`source_status`)
