# Redesign progress — calm-dashboard-ui

Branch: `ui-redesign`. Spec: `.claude/skills/calm-dashboard-ui/SKILL.md` and
`.claude/skills/calm-dashboard-ui/references/marketing-agent-screens.md`. Audit: `ui-report.md` (repo root).
One phase per stop. Before every stop: tsc 0 errors, lint no new warnings (baseline 18), `check:colors` /
`check:mantine` clean for touched files (from Phase 1), targeted screenshots of the changed screen (run the full
`npm run ui-audit:after` ONLY when the user asks for it),
review checklist light and dark, commit `ui: <phase> <screen>`, update this file.

To resume: find the first unticked box below, read its spec section, then continue.

## Baseline (Phase 0, 2026-12-03)

| Check | Result |
|---|---|
| `npx tsc -b --noEmit` | 0 errors |
| `npm run lint` (oxlint) | 0 errors, **18 warnings** (matches the audit) |
| `check-colors` (skill script, run read-only against `src/`) | **9** findings: `components/ImageInpaintEditor.tsx` 7, `components/LayerEditor.tsx` 2 (`tokens.css` is exempt; the audit counted 26 literals there) |
| `check-mantine-props` (skill script, run read-only) | **169** findings in 20 files (largest: `ContentPostDetail.tsx` 33, `Topics.tsx` 23, `Assets.tsx` 18, `Dashboard.tsx` 14, `ImageInpaintEditor.tsx` 14, `Approvals.tsx` 13) |

Screenshots: `frontend/docs/ui-audit/{before,after}/{screen}-{desktop|mobile}-{light|dark}.png` (gitignored).
Screens: login, dashboard, topics, content, post-detail, approvals, approved, assets, sources,
security-roles, not-found, canvas-edit.

## Phase 0 — Baseline
- [x] Branch `ui-redesign` created from `main` (f33b018).
- [x] Progress file created (this file).
- [x] Baselines recorded (table above).
- [x] `scripts/ui-audit-screenshot.mjs` extended: signed-out `/login`; `/approvals`, `/admin`; an unknown URL
      (`not-found`, for the Phase 3 404); `/content/posts/:id` with a real id read from the app's own
      `/content/posts` response; `/canvas-edit` with the exact params `EditVersionModal` builds (prefers a
      version with layers). Role-gated routes that redirect are skipped with a warning, not saved under the
      wrong name. 1440 + 390, light + dark.
- [x] `ui-report.md` committed on this branch (955abfe) so later sessions can read it.
- [x] `npm run ui-audit:before` — **48 screenshots** in `docs/ui-audit/before/`: 12 screens (login, dashboard,
      topics, content, post-detail (post #45), approvals, approved, assets, sources, security-roles, not-found,
      canvas-edit (post #45 v1)) × desktop/mobile × light/dark. Nothing skipped. Audit account: `uiaudit@` (Admin).
      Script fixes while running it: the app polls, so it waits for load + bounded network-idle instead of
      `networkidle`; waits up to 45 s for visible skeletons / `aria-busy` to clear; reads the API address from
      the app's own sign-in calls; clears old PNGs at the start; signs in again if the session drops mid-run.

## Phase 1 — Foundation (2026-12-03)
- [x] 1.1 Font: `@fontsource/outfit` (only new dependency) 400/500/600/700 imported in `main.tsx`; theme font `Outfit, system-ui, sans-serif`.
- [x] 1.2 Tokens: `src/tokens.css` = skill tokens verbatim + extra tier-1 palette (blue 100/700–900, slate 100–950 incl. 750/850, green 300/500, red 400/500, teal 400, LinkedIn, ink) + `--series-score`, `--canvas-selection/-outline/-handle/-layer-text`, `--overlay-working`, `--placeholder-a/-b`, `--preview-link`, `--status-info-bg-hover`, `--status-neutral-bg-hover/-border`; dark block under `[data-mantine-color-scheme='dark']` re-declares tier 2 only (slate surfaces, low-alpha white borders, dark status tints, stronger elevation + faint white ring). Old file backed up outside the repo, not needed.
- [x] 1.3 Theme: `src/theme.ts`. `brand` tuple = `var(--palette-blue-*)` (no literals; Mantine 9 handles var() colours), `violet` → brand (leftover violet usages turn blue until pages migrate), `dark` → slate tokens. Scales per SKILL.md; shadows → `--elevation-*`. `cssVariablesResolver` maps body/text/dimmed/placeholder/anchor/error/default*/primary* to tokens. `variantColorResolver` maps colour names → tones (brand/violet = action; green = success; yellow/orange = warning; red = danger; blue = info; gray = neutral) and adds the `danger` variant (typed via module augmentation). Old Card/Paper/AppShell/Input overrides removed from `main.tsx`.
- [x] 1.4 Component CSS `src/styles/ui/{buttons,fields,navigation,surfaces,overlays,feedback}.css`, attached via theme `classNames`/`vars`. Restyled: Button, ActionIcon, Input (TextInput, PasswordInput, NumberInput, Textarea, Select, TagsInput, DatePickerInput), InputWrapper labels, Combobox/Select/TagsInput dropdown + options, Checkbox, Switch, Slider, SegmentedControl, Tabs, NavLink, Pagination, Card, Paper, Badge, Alert, Divider, Accordion, AppShell, Skeleton, Table, Modal, Popover, Menu, Tooltip, Notification. Button/ActionIcon default variant set to `filled` explicitly so the resolver always runs (fixes a flat primary and an invisible disabled primary).
- [x] 1.5 Base styles `src/styles/base.css` (index.css folded in and deleted): box-sizing, min-width 320, font smoothing, `font: inherit`, `:focus-visible`, thin scrollbars, `.ui-tabular`, `.ui-eyebrow` (.13em), `.sr-only`, `ui-pop` / skeleton keyframes, reduced-motion block. Import order: Mantine → Outfit → tokens → base → styles/ui.
- [x] 1.6 Helpers: `lib/format.ts` (formatDate/Time/DateTime/Relative, IST, offset-less timestamps read as UTC), `lib/status.ts` (status table + `getStatus`, `versionStatusValue`, `roleLabel`, `ROLE_OPTIONS`), `lib/notify.ts`. All 65 toast calls in 13 files moved to `notify` by codemod; texts, ids, autoClose and persistent-loading behaviour unchanged (only tone instead of colour). `statusColors.ts` stays until Phase 5.
- [x] 1.7 API errors (UX fix) in `request()`: string detail as is; 422 list → "Field: problem" lines; 401 (not /auth/login) → token cleared, /login, toast "Your session expired. Sign in again."; 403 → "You don't have permission to do this."; network failure → "Can't reach the server. Check your connection and try again." (`ApiError`/`status` kept; network = status 0).
      **Sign-out bug fixed** (`AuthContext`): only a 401 from /auth/me clears the token; any other failure keeps the user signed in and `ProtectedRoute` shows the message + Retry (`auth/ServerUnavailable.tsx`). Verified in Chromium with mocked responses: 12/12 checks passed (unreachable /auth/me keeps token and stays on page, Retry recovers, 401 signs out with toast, plain-string and 422 messages).
- [x] 1.8 Linters copied to `scripts/`; `check:colors` / `check:mantine` npm scripts added (not in `build` yet).
      Counts: check:colors **9 → 9** (all in `ImageInpaintEditor.tsx` / `LayerEditor.tsx`, canvas drawing = Phase 4j; one is the API mask's white, which needs a `color-ok` exception, not a token). check:mantine **169 → 114** (every toast `color:` gone; the rest are page props for Phase 4). tsc 0; lint 18 (unchanged).
      Screenshots: `docs/ui-audit/after/*` (48). Every screen changed: Outfit, blue accent, gradient selected nav/primary, 40px fields, chip badges in status tones, slate dark theme, restyled tables/segmented/tabs/toasts.

Phase 1 open issues (for later phases):
- Files touched only for the toast swap still have page-level findings (colour props, `size="xs"`); they are migrated screen by screen in Phase 4.
- No Textarea has a length limit, so there is nothing to attach a live character count to yet.
- Table sticky header not on by default: the offset differs between page scroll (under the app header) and scroll containers; `TableCard` (Phase 2) will own it.
- Theme font sizes follow the skill (sm 12px, xs 11px), so pages using `Text size="sm"` for body copy now read small; fixed as each screen is rebuilt.
- `ImageTextPlaceholder` still uses Mantine `grape` (Phase 2 `ImageFrame` uses `--placeholder-a/-b`); canvas "Use this image" is still green (Phase 4j makes it the blue primary).
- Auth loading still uses the undefined `centered-page` class (Phase 3).

## Pilot: shell + Research Agent (2026-12-03)
Built to `docs/mockups/research-agent.png` at 1440 (spec values win where the image differs, e.g. the score bar uses
`--series-score` teal, not the image's blue).
- Shared components added in `src/components/ui/`: PageHeader (+ PageBody), SectionCard (+ SectionHeading, FilterBand),
  SummaryBanner (+ skeleton), FreshnessIndicator, StatusChip (kind+value or tone+label, tone icons), ScoreMeter, Notice
  (row + optional details), EmptyPanel (compact / card), IconButton (labelled, tooltip), Chip, Avatar, SearchField,
  ExternalLink, TopicCard (+ skeleton), ListBox / ListBoxRow (+ skeleton). Helper `lib/sourceType.ts`.
  CSS: `styles/ui/page.css`, `data.css`, `shell.css`; additions to `fields.css` (unit, counter, optional tag, switch
  hint, form grid), `feedback.css` (Notice, EmptyPanel), `navigation.css` (nav rows). Button `md` is now 40px.
- Shell (`AppLayout.tsx`): 68px header (60 on mobile) with 4px accent border, brand tile, product pill, theme toggle
  "Switch to dark/light mode", bell with unread badge, real account button + menu (email, "Role: Admin" via
  `roleLabel`, danger "Sign out"); 280px sidebar with one rounded panel and Create / Review / Library / Admin groups
  (role-gated), prefix-matched active row with `aria-current`, links are real `<a>`s. Below 62em the burger
  ("Open/Close navigation") opens a Drawer; tapping a row or resizing closes it.
- NotificationBell: polling (20s), open-refresh, mark read / mark all read unchanged; `Menu.Item` rows (keyboard
  reachable), unread dot, relative time with IST tooltip, EmptyPanel "No notifications yet.".
- Research Agent (`Dashboard.tsx`): loads today's run on open (`getTodaysTopics`, 404 = none) so results survive
  refresh; freshness pill "Researched today at HH:MM IST" / "No run yet today"; run band (Industry, Topics to generate
  + "topics" unit, "Ignore today's cached results" switch, 40px "Generate topics"); info Notice while running;
  SummaryBanner (Status chip, From cache / Fresh run, Web search, Generated IST, "Open in Topics"); warnings Notice
  that expands; 3/2/1-column TopicCards (rank, source chip, ScoreMeter, Open source, Today), first 6 + "Show all
  {n} topics"; "Add your own topic" two-column form with live character counts (the backend has no length limit, so
  count only), required asterisks in danger-solid; "Your submitted topics" with search pill (client-side, name +
  caption), boxed list newest first, scrolls after ~6 rows. States: banner + card skeletons; no run today
  EmptyPanel; 0 topics -> "Run again" (ignores cache); own topics skeleton / error Notice + Retry / empty / no match.
  Kept: research call and params, persistent toast texts, own-topic fields + validation + toasts.
- Checks: tsc 0; lint 18 (baseline); check:colors 9 (unchanged, canvas only; 0 in touched files);
  check:mantine 114 -> 98 (0 in touched files).
- Click-through (Playwright, real backend): sign in; generate topics (first run of the day was fresh, 85s; second
  run cached, 5s); add own topic (toast, form cleared, row first, Open source link); search filters / no-match text;
  dark toggle + relabel; bell menu; account menu shows email + "Role: Admin"; sign out -> /login; sign back in;
  /content/posts/45 highlights Content; mobile burger opens drawer, tapping Topics navigates and closes it.
  Note: the click-through left one test topic "UI pilot check 11:33:22 (test topic)" for IT (no delete endpoint).
- Screenshots: `docs/ui-audit/after/dashboard-*` vs `before/dashboard-*`.
- Found after the audit run: pages not yet rebuilt lost their gutter (AppShell padding is now 0); `.ui-main > :not(PageHeader/PageBody)` restores 18px 24px 28px until each page moves to PageHeader/PageBody. Verified on Topics.
- Also in this commit, inert until the next step: sidebar-rail CSS in `shell.css` and IconButton `danger`.

Still to do from Phase 2: Dialog, Hashtags, SelectionBar, PersonCell, AppErrorBoundary / NotFoundPage / AccessDenied, duplicates replaced.
Still to do from Phase 3: sign-in page + signed-in redirect from `/login`; 404 route; error boundary; auth-loading
state (`centered-page`); AccessDenied for the wrong role.

## User requests after the pilot (2026-12-03): sidebar toggle, Content page, theme refresh
- **Sidebar show/hide (desktop):** toggle button top-right of the nav panel ("Collapse sidebar" / "Expand sidebar",
  `aria-expanded`, Ctrl+B / Cmd+B, tooltip). Collapses the 280px panel to an 84px icon rail with an animated width
  (AppShell 240ms ease-out), labels fade, section titles become hairlines, rows get tooltips, the icon flips with a
  small spring. Choice remembered in localStorage (`ma-nav-collapsed`). Hidden below 62em, where the drawer is used.
- **Content (4c):** PageHeader (CREATE / Content); TableCard "Posts" with summary and FilterPills (All, Drafting,
  Awaiting approval, Approved, with counts; zero-count pills disabled; arrow keys move). Columns Topic (real link,
  2 lines, "(topic removed)" in tertiary), Status (StatusChip), Platforms (icon + name + StatusChip), Created (IST date,
  full time on hover), Delete (IconButton danger). Whole row opens the post. Delete uses ConfirmDialog "Delete this post
  and all its versions? This can't be undone." States: skeleton rows, error Notice + Retry, "No posts yet." + "Go to
  Topics", "No {status} posts." + "Show all posts". Kept: list call, client-side filtering, delete call, toasts.
  New shared parts: `TableCard`, `FilterPills`, `ConfirmDialog` (`styles/ui/table.css`).
- **Theme refresh (tokens only):** light neutrals moved from neutral grey to cool "mist" greys that sit with the
  blue accent (canvas #eceff5, crisper card shadow, tertiary text 3.7:1 instead of 2.6:1); dark moved from Tailwind
  slate to a deeper "midnight" scale with clearer steps (page #080d19 < sidebar/bands #0d1424 < cards #152036), a
  faint top highlight on cards and panels, softer hairlines. Mantine's `dark` tuple follows. Accent and status colours
  unchanged. Contrast checked: dark tertiary on cards ~4.7:1, light secondary on white ~6.1:1.
- Fix found while checking 390px: an `.sr-only` table-head cell widened the page to 718px; `.ui-table-card-body`
  is now `position: relative`.
- Checks: tsc 0; lint 17; check:colors 9 (canvas only); check:mantine 98 -> 92 (0 in touched files).
  Click-through: collapse, rail width 84, relabel, remembered after reload, Ctrl+B expands; Approved filter shows only
  approved rows; delete dialog Cancel closes (nothing deleted); row click opens the post and Content stays highlighted;
  no toggle on mobile.

## Post detail: header + version cards (4d, partly) (2026-12-03)
- **Header:** PageHeader with a back button ("Back to Content"), eyebrow CONTENT, topic title, caption clamped to
  2 lines (full text on hover), "Updated HH:MM:SS IST" freshness pill (refreshes with the 20 s poll).
- **View bar** (one card): platform tab (icon, name, status chip, "N versions"), "Preview" Desktop/Mobile segmented
  control with icons, the "see more" fold in plain words, Compare switch with tooltip. Turning Compare on opens every
  version so the highlighted hook (first sentence) and closing line are visible; highlights now keep the post's line
  breaks. Wraps cleanly at 390px.
- **Version cards:** grid sized by version count (1 card capped at 560px, close to LinkedIn's feed width; 2 or 3 share
  the row; 2 columns at <=1280, 1 at <=780); cards in a row stretch so action footers line up. Head: "Version N",
  StatusChip (Draft / Pending approval / Chosen, or "Regenerating…" / "Generating image…"), character count.
  Body: "Needs a look" warning Notice, LinkedIn preview (whole image, shimmer, "View full image"), Hook chip, image
  brief (1 line, full on hover), "Image content" disclosure (layout chip, text on the image, what the image should
  show), "About this version" note. Footer: one primary ("Choose this version" / "Pending approval" / "Chosen"),
  Edit, Copy caption, and a "More actions" menu (Regenerate, Generate/Regenerate image, Enhance — coming soon,
  Delete version). Chosen card has a green ring, pending an amber ring.
- **UX fixes:** delete version and un-choose now confirm in a ConfirmDialog; Copy caption added (clipboard only).
  Kept: every API call, toast, live-region message, 20 s poll, canvas "version saved" message, arrow-key move between
  cards and Enter to choose, EditVersionModal and ImageLightbox wiring.
- New shared parts: `ImageFrame`, `Disclosure`, `CopyCaptionButton`; `PageHeader` `back` prop; `IconButton`
  `loading` prop; `.ui-menu-hint` (second line in menu items); `styles/ui/version.css`.
- Not yet in 4d: EditVersionModal and ImageLightbox restyle.
- Checks: tsc 0; lint 17; check:colors 9 (canvas only); check:mantine 92 -> 71 (0 in touched files); 390px page
  width 390. Click-through: Compare adds hook/closing highlights on both versions; menu items and hints; Delete
  version opens the confirm (Cancel, nothing deleted); ArrowRight moves focus to Version 2.

## Content views, image viewer, Edit version (2026-12-03, user request)
- **Content page views:** Board / List switch in the page header (remembered, `ma-content-view`, Board by default).
  Board = three columns by post status (Drafting "No version chosen yet", Awaiting approval "A version is waiting for
  review", Approved "Ready to publish"), coloured top rule + dot + count; cards show platform, topic (3 lines), IST date
  and Delete (confirmed). The whole card opens the post (stretched title link). No drag: status follows the approval
  workflow. Columns scroll sideways at <=1024px and stack at <=780px. List = the existing table with filter pills.
- **Image viewer:** full screen, the whole picture always fits the window (no scrollbars); "Open original" and Close
  buttons; Esc or a click outside the image closes it.
- **Edit version dialog:** rebuilt. Removed "Image text", "Internal note" and the "Ask AI to edit" tab (user request).
  Canvas row ("Open Canvas"), Caption with count, Hashtags. Footer says what will happen. When only hashtags changed:
  "Save to version N" (in place, keeps the image) next to "Save as new version"; in-place is disabled for Chosen /
  Pending approval versions. "Save as new version" is disabled until something changes.
- **Backend (user-approved):** `POST /content/posts/{id}/update-version-hashtags` replaces one version's hashtags in
  place; 409 for a chosen or pending version; writes an AuditLog. Client: `api.updateVersionHashtags`.
  Needs a backend restart (uvicorn runs without --reload). Tested on a copy at :8001: same-value save 200 with hashtags
  and image unchanged; chosen version 409.
- Checks: tsc 0; lint 17; check:colors 9; check:mantine 71 -> 69 (0 in touched files); 390px width 390.

## Canvas window redesign (4j) (2026-12-03, user design)
- Built from the user's mock-up: top bar (close, "Edit image" + "N unsaved edits", Post · platform · version · topic,
  Undo/Redo, Compare with `\`, Discard changes, Save as new version), tool rail (Move V, Brush B, Select area M,
  Eraser E, Hand H; Text T opens Layers; Add image I jumps to brand assets; shortcuts), dotted stage with the picture
  and its size ("1024 × 1024 · LinkedIn square"), floating tool options (area size, brush size, Undo stroke, Invert,
  Clear), prompt box below the picture (prompt, Blend/Sticker · selection, Variations 1-3, Generate), and the review
  card (quoted prompt, Edit prompt, Variation N of M with arrows, Discard, Regenerate, Keep variation) with
  "Preview · variation N" tag and outline-only selection. Side panel: AI edit / Layers tabs; Edit mode; Quick prompts;
  Brand assets (click = sticker prompt naming the asset; Manage / Upload open Brand assets); Variations (crops of the
  selected area); History (click to jump; undone steps dimmed; "Not kept yet" preview row). Bottom bar: zoom - / % / + /
  Fit (Ctrl+wheel too), size · format, LinkedIn crop guide (1.91:1), compare hint, Shortcuts dialog.
- Layers tab rebuilt on the same frame: rail (Move, Hand), selected-layer tool bar (Bring forward, Send backward,
  Delete), layer list with actions, Reset layout; new undo/redo, arrow-key nudge, Delete key, zoom, compare.
- Kept: inpaintImage / renderLayers / editVersionManual calls, the yes/no save confirmation, postMessage to the
  opener, error and success toasts. Removed the "Pick a result" info toast (it covered Save; the review card says it).
  New: confirm before closing with unsaved edits, confirm before Discard changes.
- Left out on purpose: the mock-up's "Feather" slider (the server already blurs selection edges by a fixed amount, so
  a slider would do nothing) and "For this post" prompts (no data for it).
- Files: `components/canvas/CanvasChrome.tsx`, `components/canvas/canvasUtils.ts`, `styles/ui/canvas.css`;
  `ImageInpaintEditor.tsx`, `LayerEditor.tsx`, `CanvasEditPage.tsx` rewritten. Canvas colours now come from tokens
  (`--canvas-*`), so check:colors is 0.
- Checks: tsc 0; lint 16; check:colors 0; check:mantine 69 -> 54 (0 in canvas files). Tested in Chromium at 1400×900,
  light and dark, with the AI call mocked (no images generated, nothing saved): area select, prompt, review, arrow
  switch, keep -> "1 unsaved edit", Save opens the confirm (cancelled), shortcuts dialog, Layers tab.

## Topics page (4b) (2026-12-04, user design)
Built from the user's mock-up (everything except the "Run research" button).
- `Topics.tsx` rewritten on `PageHeader` / `PageBody` / `TableCard`: toolbar "All topics" + count chip, a summary line
  ("IT · created in the last 7 days · newest first · Clear filters") and a search pill with a "/" key hint (focuses it).
  A filter row with labelled fields: Industry, Source (labels from `lib/sourceType.ts`), Origin (All / Research Agent /
  Manual) and Created (Any time / Today / 7 days / 30 days / Custom range in a popover). Table: checkbox, Topic
  (title opens the details dialog, full caption in a tooltip), Source chip, `ScoreMeter` (blue bar here), Run chip,
  Origin (Research Agent tile, or avatar + author), Created (date + IST time), View details / Open source buttons.
  Footer "Showing 1-8 of N topics" + numbered pagination. Selected rows get a blue tint.
- New shared parts: `SelectionBar` (floating "{n} topics selected / Clear / Send to Content Agent"), `ChoiceBar`
  (joined option buttons with a check mark), `SearchField` `shortcut` prop, `TableCard` `count` and `band` props.
  CSS in `styles/ui/topics.css`.
- Topic details dialog (no gradient header) and `GenerateContentModal` restyled with plain classes; the toast buttons no
  longer use `size="xs"`.
- Behaviour kept: same `listTopics` query parameters, 350 ms search debounce, selection across pages, generate call and
  both background toasts. Changes the mock implies: page size 12 -> 8, the date filter now starts at "7 days" (it
  started at today, which was usually empty), and "Custom" replaces the Single/Range switch (pick one day twice for a
  single date). The ID column was dropped, as in the mock.
- Checked: tsc 0, oxlint 12 warnings (was 14; the old `setPage` and `setLoading` effects are gone), `check:colors`
  clean, `check:mantine` clean for these files. Screenshots at 1440 light/dark and 390 light; empty state, custom
  range, details dialog, generate dialog and page 2 clicked through with Playwright.

## Brand assets page (4g) (2026-12-04, user design)
Built from the user's mock-up.
- `Assets.tsx` rewritten on `PageHeader` / `PageBody` / `SectionCard`. Left: "Upload an asset" with a drop area (after
  choosing a file: thumbnail, name, "PNG · 600 × 600 · 84 KB", remove button), Name with a live hint ("Specific and easy
  for the Visual Agent to match" / "Too generic" for names like badge1 or final_v2), Type as pills, "When should it be
  used?" with an "n / 300" counter, a Good / Avoid naming notice, required-fields note and "Upload asset".
  Right: "Library" with a count, search, filter pills with counts per type, and a card grid. Each card: preview on a
  checkerboard with a file-type tag, name, type chip, Auto-placement / Reference only chip (tooltip explains it),
  2-line description, "Added {date}", Preview (or Open file) and Delete. Fonts show "Aa" drawn in the uploaded font
  itself; PDFs show a PDF tile.
- New shared parts: `FileDropzone`, `ChoiceBar` `variant="pills"` and `showCheck`; CSS in `styles/ui/assets.css`.
- Delete now asks in a `ConfirmDialog` (was a small popover). Empty and no-match states use `EmptyPanel`.
- Behaviour kept: accepted file types, the validation toasts (the form is `noValidate` so they show instead of the
  browser's bubbles), upload and delete calls. Added to match the mock: a 10 MB client-side limit (the backend has none)
  and a 300-character limit on the description.
- Checked: tsc 0, oxlint 12 warnings, `check:colors` clean, `check:mantine` clean for these files. Screenshots at 1440
  light/dark and 390; with a mocked list of six assets (PNG, SVG, font, PDF) the filter pills, search no-match, preview,
  delete dialog and empty state were clicked through with Playwright. Nothing was uploaded or deleted.

### Brand assets: description strength, uniqueness and "Write with AI" (2026-12-04, user request)
- Backend (`visual_agent/asset_descriptions.py`, tested in `tests/test_asset_descriptions.py`): scores a description
  0-100 on six checks (long enough, says when to use it, names a topic, adds more than the name, says when not to,
  different from the other assets), banded Too vague / Needs work / Good / Strong. Compares it to every other asset's
  note (shared meaningful words + wording; >= 0.8 is a duplicate, >= 0.5 a warning) and checks the name for a
  duplicate (ignoring case and punctuation).
- `POST /assets/check-description` (live check), `POST /assets/suggest-description` (AI writer: text only, from the
  name, type, file name, any draft and the other assets' notes; one retry with the problems spelled out) and
  `POST /assets/upload`, which now refuses a duplicate name or description (409), a description under 35 points or
  over 300 characters (400). The AI never sees the file, so the "pixels never reach a model" rule still holds.
  Thresholds are constants at the top of the module.
- Frontend: strength meter under the description (`DescriptionStrength`), name hint turns into a warning when the
  name is taken, "Write with AI" / "Improve with AI" with an Undo, textarea grows with its text.
- Note: uvicorn's `--reload` hung on reload while the browser held connections; restart the backend after backend edits.

## Sources page (4h) (2026-12-07, user design + data rule)
- Rule: a file uploaded to add sources is read for its links and discarded. Every link becomes its own `sources` row and
  the file is never stored. `sources` keeps `source_type`, `category`, `url`, `created_at` plus the internal `industry_id`
  and `auto_fetchable`; the table and the API show only Type, Category, Name / URL and Added.
- Backend: `app/source_links.py` reads .xlsx (hyperlinks behind display text too, a "Category" column, or the old Social
  Media Repository layout with its own types and categories), .csv, .docx, .pdf (clickable links) and .txt; old .xls/.doc
  are refused with "save it as .xlsx/.docx". Type is worked out from the link (YouTube = video, LinkedIn = eBook and never
  auto-fetched, anything else = blog). Links already in the list are skipped, ignoring case, a trailing slash and a #fragment.
  A file with no links, an empty file or one over 10 MB is refused with a plain sentence. `POST /sources/upload` returns
  `{found, added, skipped, categories, warnings}`; `GET /sources` returns newest first. Tests: `tests/test_source_links.py`.
- Removed: the `note`, `original_filename` and `file_extension` columns (`scripts/drop_source_file_columns.py` saved a CSV of
  the table to `backend/_backups/` first and dropped them; only one source had a note, and it is in that backup), the
  "upload" source type, the Research Agent's stored-file reader (`file_fetcher.py`) and the upload storage helpers.
- Frontend: `Sources.tsx` rebuilt on `PageHeader` / `TableCard`: "Add source" button, "Sources for IT" with a count, a
  one-line summary, Industry select, search, type pills with counts (All / YouTube / eBooks / Blogs), a Category filter, 10
  rows per page with `PaginationBar`. The "Add a source" dialog takes only a file and says the file isn't kept. The Note
  field is gone.
- Categories are dynamic: there is no category field in the dialog. Each link takes it from the file (a Category column, a
  heading row, the sheet name, a Word heading or a heading line in text/PDF); links with none go under "Uncategorized".
  The import result reports the categories found.
- Checked: tsc 0, oxlint 10 warnings, `check:colors` and `check:mantine` clean, 94 + 17 backend tests; live upload of a text
  file (3 links: 2 added, 1 skipped as a duplicate, nothing written to disk) and the three error cases; the test rows were
  removed afterwards.

## Review workflow (4e, 4f; 2026-12-07, user request + architecture PDF)
- Flow (per platform): Drafting -> Awaiting approval (version chosen, not submitted) -> Marketing approval -> Director
  approval -> Ready to post -> Scheduled -> Posted. Defined once in `backend/app/workflow.py` (statuses, who may review at
  each stage, own-post refusal, IST schedule parsing); applied by `_recompute_status` in `routers/content.py`.
- Roles: new `director`. Marketing Head reviews at Marketing, Director at Director, Admin at either; nobody reviews a
  post they created or submitted. A rejection needs a comment, clears the choice and returns the post to Drafting
  ("Changes requested"); the creator fixes it and submits again. Every step is audited and notifies the people involved.
- Posting: any role can Schedule (IST in, UTC stored) or Post now once the Director approved. The app does not post to
  LinkedIn (no API access yet): `app/scheduler.py` sends a due reminder to whoever scheduled it and the owner, and a
  person confirms with "I posted it" (optional link). A LinkedIn publisher can plug in later.
- Backend: `ApprovalRequest.stage`; `post_platforms.scheduled_for/scheduled_by_id/posted_at/posted_by_id/post_url/
  due_notified_at`; `choose-version` (any user, one chosen version), `submit-for-review`, stage-aware `approve`/`reject`,
  `schedule`, `unschedule`, `mark-posted`; `GET /approval-requests?stage=` (role-filtered); `/selected` returns only
  Ready/Scheduled/Posted. `scripts/migrate_review_workflow.py` (backs up first, idempotent) moved the 15 existing posts:
  6 "Awaiting approval" with nothing chosen -> Drafting, 8 Approved -> Director approval (4 had several chosen versions;
  the most recently chosen was kept).
- Frontend: Content board with the four columns (+ "Changes requested" chip, link to the Approved page), post detail with
  Choose -> Submit for review -> "In Marketing/Director review" -> Approved, a review panel (notices + history),
  Approvals rebuilt as a two-stage queue (Approve, Request changes with a required comment, own posts blocked),
  Approved rebuilt with Post now / Schedule / Cancel schedule / I posted it. Security roles lists Director.
- Checked: 144 backend tests (25 new for the rules); an end-to-end run against the real API with throwaway users and posts
  (50 checks: every role, every refusal, schedule, due reminder, posted, reject and resubmit), all removed afterwards;
  tsc 0, oxlint 8, `check:colors` and `check:mantine` clean; Playwright at 1440 / 390, light and dark.
- Not built yet (per the PDF): the LinkedIn publisher with retries and "Checking" states, review emails and the 24-hour
  reminder, and a reviewer's direct edit. No user holds the Director role yet: assign it in Security roles.

## Phase 2 — Shared components (`src/components/ui/`)
- [x] PageHeader
- [x] SectionCard
- [x] TableCard
- [x] StatusChip
- [x] ScoreMeter
- [x] Notice
- [x] EmptyPanel
- [ ] Dialog
- [x] ConfirmDialog
- [x] IconButton
- [x] CopyCaptionButton
- [ ] Hashtags
- [x] ImageFrame
- [x] Disclosure
- [ ] Lightbox
- [x] SummaryBanner
- [x] FreshnessIndicator
- [x] FilterPills
- [ ] SelectionBar
- [ ] PersonCell
- [ ] AppErrorBoundary, NotFoundPage, AccessDenied
- [ ] Duplicates listed in the audit replaced

## Phase 3 — Shell, sign-in, app-level states
- [x] Shell header, account menu, grouped navbar, content area
- [x] NotificationBell restyle
- [x] Shell UX fixes (prefix-matched nav, mobile burger closes, burger labels)
- [ ] Sign-in page (Appendix B) + signed-in redirect from `/login`
- [ ] 404 route, error boundary, auth-loading state, AccessDenied for wrong role

## Phase 4 — Screens
- [x] 4a Research Agent (`/`)
- [x] 4b Topics (`/topics`, GenerateContentModal)
- [x] 4c Content (`/content`)
- [x] 4d Post detail (header + version cards, EditVersionModal, ImageLightbox) (`/content/posts/:id`, EditVersionModal, LinkedInPostPreview, ImageLightbox)
- [x] 4e Approvals (`/approvals`)
- [x] 4f Approved (`/approved`)
- [x] 4g Brand Assets (`/assets`)
- [x] 4h Sources (`/sources`)
- [ ] 4i Security Roles (`/admin`)
- [x] 4j Canvas window (`/canvas-edit`)

## Phase 5 — Finish
- [ ] Remove unused files (`statusColors.ts`, old `EmptyState`, `StatusChip`, `NeedsAttention`, `ImageLightbox` if replaced, `assets/hero.png`, `react.svg`, `vite.svg`); list unused packages (`@mantine/form`)
- [ ] `check:colors` and `check:mantine` 0 findings; both added to `build`
- [ ] tsc 0 errors; lint ≤ 18 warnings
- [ ] Full checklist at 1440 / 1120 / 780 / 520 / 375, light and dark
- [ ] Final `ui-audit:after`; before/after summary per screen below

## Notes / open issues
- The skill shipped as a zip (`.claude/skills/ui-design/calm-dashboard-ui.skill`); it was extracted to
  `.claude/skills/calm-dashboard-ui/`. An older, different skill file exists at `.claude/skills/ui-design/Skills.md`;
  it is not used. `.claude/` is gitignored, so the skill isn't in the repo.
- Spec vs code to check in Phase 1: SKILL.md says the dark block goes under `:root[data-theme='dark']`, the
  build spec says `[data-mantine-color-scheme='dark']`. The app uses Mantine's attribute, so the build spec wins.
- **Phase 1 (1.7, API errors):** `AuthContext` clears the token when `/auth/me` fails for *any* reason (network
  error, aborted fetch on navigation), not only on 401, which signs the user out on a slow backend. Found while
  taking screenshots. Fix there alongside the "401 → sign out" UX fix: only clear the token on a 401.
- Backend (out of scope, report only): `GET /content/posts?industry=IT` takes ~16 s and answers without auth.
- Baseline facts visible in the before shots: the unknown URL renders a blank white page; Topics shows "No topics
  match" by default (date filter starts at today); Security Roles overflows horizontally at 390px.
