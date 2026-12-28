# Marketing Agent - Backend

First piece built: the **Research Agent**, now backed by a real PostgreSQL
database and exposed through a FastAPI skeleton. It finds the day's top
trending/engaging topics for an industry and writes a social-ready caption for
each, grounded in a real fetched source (never invented).

Scope for now: a single industry, **IT** (the Microsoft D365/Azure/Fabric/Power
Platform ecosystem from `Social Media Repository.xlsx`). Other industries can
be added later by inserting rows into the `sources`/`industries` tables.

## Architecture of this slice

- **Database**: PostgreSQL, running locally as a portable (no-install, no
  admin rights) instance under `backend/pg/`. Schema covers all 17 tables from
  the architecture doc (`app/db/models.py`, `video_transcripts` added beyond
  the original 16) - only a subset is used by the Research Agent today; the
  rest (posts, post_versions, assets, platform accounts...) are there as the
  foundation for the Content, Visual, Edit, Packager and Publisher agents to
  come.
- **API**: FastAPI (`app/main.py`, `app/routers/research.py`) - the one entry
  point a future web app would talk to. Each call is tracked as a `jobs` row
  and an `audit_log` entry, matching the architecture's data model, even
  though for now the job runs synchronously inside the request (no separate
  polling worker yet - not needed until an agent's runtime justifies one).
- **Research Agent** (`research_agent/`): sources -> fetch -> rank -> cache,
  re-pointed at Postgres instead of local JSON files. The cache is
  append-only: a `--refresh` always inserts a new `research_runs` row (and
  its own `topics`) rather than overwriting the previous one, since the same
  industry can reasonably be refreshed several times in one day and every
  attempt is worth keeping. "Today's cached topics" (used when no `--refresh`
  is passed) just means the *latest* row for that industry/date.
- **Configurable topic count**: how many topics to generate (5, 10, 15...) is
  a per-request parameter (`--topics N` on the CLI, `topics_per_run` on the
  API), not a fixed server setting - a future UI can offer this as a simple
  selector. A cache hit only reuses a prior run that asked for the *same*
  count, so asking for 5 never silently returns a cached run of 10 (each
  count gets its own `research_runs` row, same append-only model as above).
  Valid range: `MIN_TOPICS_PER_RUN`-`MAX_TOPICS_PER_RUN` in `config.py`
  (currently 1-50).
- **Topics from blogs, videos from the Video Agent (Marketing team's rule)**:
  1. *Topic generation* (Research Agent) reads the **blog sources first**.
     YouTube and eBook sources never become topics. Each topic is built from
     all the articles about the same announcement (`research_agent/improved.py`;
     an earlier version that made one topic per article was removed on
     14 Dec 2026). A topic's main source (the link the Content Agent reads) is
     always an official Microsoft page, on microsoft.com or one of its
     subdomains (`research_agent/sites.py`), the newest one if there are
     several; a topic with no official Microsoft page is not made (since
     17 Dec 2026). Marketing's rules for every run:
     - **Maximum article age: 14 days.** Only articles published in the last
       `RESEARCH_MAX_ARTICLE_AGE_DAYS` days (default 14, counted back in whole
       IST days from the day of the run) can become topics, from the blogs and
       from the web search; older articles and articles with no date are left
       out (the process log names them). (The major/minor update labels and
       their 7- and 14-day windows were removed on 14 Dec 2026; that version
       is kept in the git branch `7-and-14-days-window`.)
     - **Never the same topic twice.** The model that
       writes the topics also gets the topics made for the industry in the
       last `RESEARCH_TOPIC_HISTORY_DAYS` days (default 15, counted back in
       whole IST days), the newest `RESEARCH_TOPIC_HISTORY_MAX` of them
       (default 30), each with its summary, as a numbered list
       (`research_agent/topic_history.py`; Marketing's rule of 17 Dec 2026). That covers every
       run and refresh (also the earlier version's topics), and topics added
       by hand. A topic whose post
       was deleted or rejected still counts; other industries' topics don't.
       Each line has the day its news came out (the earliest stored article
       date; else the fetch log's date of its main article; else "made" and
       the day it was made), its pillar, its name, its summary (the topic's
       short brief) and its articles' titles. A topic made
       twice is listed once. The model must not make a topic about an
       announcement already in the list, even from different or recap
       articles, and names the one a topic repeats (`repeat_of`). A different
       product, or a different feature of the same product, is never a
       repeat. Every topic marked as a repeat gets a second check: one model
       call compares it with the topic it names
       (`research_agent/repeat_check.py`), and it is left out only when that
       check agrees it is the same announcement (a run once lost "What's new
       in Dynamics 365 Field Service" as a "repeat" of the Commerce topic). The
       code leaves such topics out and lists them on the Research page, in the
       run's `repeats` and in the log. A later, different announcement on
       the same feature (preview, then generally available) is a new topic.
       In the web search step this run's
       blog topics join the list, and the search is told every name in it.
       This is on top of the link rule below, which only catches the exact
       same article.
     - **Citations: which line is taken from where** (since 14 Dec 2026). For
       every sentence of a topic's caption and short brief, the model that
       writes the topics names the articles it took a fact from and the exact
       words it took (3 to 30 words); since 17 Dec 2026 every sentence must
       cite one, the hook too (`research_agent/citations.py`). The code checks every quote really is
       in that article's title or summary (the only text the model reads);
       broken citations get the one retry, and a quote still not found is
       never shown: the sentence is marked "source not confirmed". A sentence
       the retry leaves uncited keeps the first answer's checked citation (a
       retry once dropped every brief's citation). Blog and
       web search topics alike. The citations are saved with the topic's
       details in `audit_log` (no table change), returned with the run and by
       `GET /topics/{id}/sources`, written to the run's output file and log,
       and shown as numbers after each sentence on the topic cards and in the
       Topics page's topic details. Topics made earlier, and topics added by
       hand, have none.
     - **Web search fills the gap.** If the blogs give fewer good topics than
       asked for, the agent searches the web (Foundry's hosted `web_search`
       tool) for recent pages and news inside Dynatech's scope, then makes
       topics from them the same way (`research_agent/web_fill.py`). For each
       news story the search is asked for 2 or 3 pages from different sites
       (the official Microsoft page and technology news sites), so a web
       topic can have several sources (since 17 Dec 2026; before, it kept one
       page per story). Only the
       links the search really returned are used (if its answer cites no
       page at all, the log shows what it wrote and the search is asked once
       more); the code reads each page
       itself (`fetchers/web_page.py`, the Content Agent's safe download:
       public sites only, HTML only, 1.5 MB; it waits up to 25 s, since
       Tech Community pages are slow) for its real title, summary and
       published date, and drops pages with no date or older than the age
       limit. Pages on Microsoft Learn and docs.microsoft.com (documentation,
       not news) and on community.fabric.microsoft.com (it refuses automated
       readers) are never used (`SKIPPED_SITES`); the search is told so, and
       the code skips them too. Web topics have `source_type="web_news"` (shown
       as "Web search"), go through the same checks (the scope judge too)
       and come after blog topics with the same score. Every story needs
       its official Microsoft page: the search is told so, and a web topic
       without one is not made. A page with the same title as another (a
       repost) is left out, keeping the official one. If
       the web search finds too few as well, the run is `partial` with a
       warning. Switch it off with `RESEARCH_WEB_FILL=0`.
     - **More sources for blog topics** (since 17 Dec 2026). The blog
       sources rarely report the same announcement twice, so a blog topic
       usually had one source. After the blog topics are chosen (before the
       web search fill), one web search looks for other pages that report the
       same announcements; the code reads each page (same rules: skipped
       sites, links already read or used, the age limit, the title check),
       and one more model call says which topic's announcement each page
       reports, or none (a page about the same product but different news is
       no match). A matching page is added to its topic as a supporting
       source ("Web search: site"): one page per site, at most 2 added per
       topic, 5 sources at most, never a site the topic already has, never a
       copy of its article (same title) and no reposts, aggregators, event
       listings, forums or tutorials. The
       topic's main link stays, and the added links count as used for later
       runs. Then one model call writes the caption and short brief of those
       topics again from all their sources, picking the best facts, with a
       citation for every sentence (a fact from an added page cites that
       page, so the page shows its number); the code checks every quote and
       keeps the new text unless the first one has more sentences with a
       confirmed source. It never fails a run (a problem is logged). Switch
       it off with `RESEARCH_MORE_SOURCES=0`.
     - **How a blog source is read** (`research_agent/fetchers/blog_fetcher.py`).
       Its RSS feed first: the newest `RESEARCH_CANDIDATES_PER_SOURCE` entries
       (default 5), each with the feed's own title, link, publish date and
       summary. Only publish dates are used, never an "updated" date (an old
       article edited yesterday is still old): `<pubDate>`, `<published>`,
       `<issued>`, `dcterms:issued`, and `dc:date` only in a feed with no
       edited-date tag (`<updated>`, `<modified>`, `dcterms:modified`;
       feedparser files `dc:date` with those). An entry the feed gives no
       publish date or summary gets them from its article page's metadata
       (`article:published_time`, `datePublished`, the description), else
       the date from its link (`/2026/12/10/`). With no
       feed, the links on the source's page that may be articles are opened
       (menus, header, footer, other sites and the page itself are skipped;
       links with a date or inside an `<article>` come first) and only those
       whose page or link has a publish date are kept, newest first. Pages
       with no date (product or pricing pages) are dropped, and a source that
       gives no dated article at all is listed as skipped with that reason.
       Article pages are read with the same safe download as the web search,
       four at a time per source.
     - **Broken sources stay.** A blog source that fails (for example HTTP
       404) is only listed as skipped in the run's warnings and the log; it
       is not removed or disabled, so Marketing can decide what to do with it.
     - **A link is used once.** An article that was the main or a supporting
       article of an earlier topic (any run) is not used
       again; deleting a topic frees its links.
  2. *Video Agent* (`video_agent/agent.py`, `POST /videos/run`, the Video
     Agent page) keeps the newest regular YouTube videos (never Shorts) from the
     YouTube sources that are **3 minutes or shorter** and **inside Dynatech's
     scope** (1-10 per run). YouTube is read through the **YouTube Data API
     v3**: set `YOUTUBE_API_KEY` in `backend/.env` (a Google Cloud API key
     with the YouTube Data API v3 enabled; read at run time, so no restart
     is needed). Without a key, or when the key is refused or the daily
     quota is used up, the run stops with a plain message. Cheapest checks
     first: each source's channel (`channels.list`, from its `@handle`,
     `/channel/` or `/user/` link) and its 15 newest regular videos
     (`playlistItems.list` on the channel's `UULF` list, so Shorts are never
     read; newest first; videos already kept or turned
     down are skipped) -> title word check -> length and full description
     for the batch in one call (`videos.list`; live and upcoming videos
     wait) -> the scope judge, one call per batch. Each Data API call costs
     1 unit of the 10,000-unit daily quota; a run uses about 25. The judge
     reads the title and the YouTube description (up to 3,000 characters);
     it is not given the source's category label. A run reads no subtitles
     (Marketing team, 18 Dec 2026): the judge decided the same from title
     and description alone, and YouTube blocks a computer's subtitle
     requests for a while after many of them.
     A run looks at most 40 videos. The channel name is YouTube's own. The
     `videos` table keeps only title, YouTube's description, duration,
     channel name, link, YouTube id and upload date; subtitles are not kept.
     Every decision (kept, too long, out of scope, with the reason) is
     written to `audit_log` (action `video_checked`), one database write per
     step, so no later run checks the same video again; a check that failed
     this time (page or judge unreachable) is not written and is retried
     next run. Create or rebuild the table with
     `python -m scripts.create_videos_table` (an older layout is backed up
     to `backend/_backups/` as CSV first).
     Every run writes a step-by-step process log (channels, each check, the
     judge's instructions, input and raw answer, each decision, the result
     and the YouTube quota used) to
     `backend/video_agent_logs/video_agent_<time>_<industry>.log`, so runs
     can be compared; the run's notice on the Video Agent page names the
     file. The folder is git-ignored; old logs are kept until deleted by
     hand.
     **Caption for posting a saved video** (`app/video_captions.py`,
     `video_agent/transcripts.py`, `video_agent/subtitles.py`,
     `video_agent/caption.py`): when a video is saved, its transcript is
     read once with yt-dlp (the uploader's English subtitles, else YouTube's
     automatic English captions; `curl_cffi` lets yt-dlp ask as a browser
     would) and stored in `video_transcripts`; a transcript YouTube couldn't
     give at that moment is read when the caption is first written. In the
     saved video's Preview, Generate caption asks
     `POST /videos/saved/{id}/caption`: the Content Agent's model writes a
     caption from the stored transcript (title and YouTube description when
     there is none) as Marketing's guidelines describe the Saturday video
     caption (`Guidelines/DynaTech LinkedIn Content Guidelines.docx`, 21 Dec
     2026): a short hook line of at most 12 words; one or two sentences on
     what the video shows and why it matters; then exactly "🎥 Watch the video
     to see it in action." and 3 or 4 broad hashtags. Simple words ("AI",
     "Copilot" rather than technical terms). Never the names of people in the
     video, their company or customers, the video's length, phrases about who
     shares it ("watch the clip above"), or DynaTech's name unless the video
     is DynaTech's; no email or link. The rules are checked in code with one
     retry; the last line is put right in code. The caption is kept in `audit_log` (action
     `video_caption_written`, entity = the kept video), so asking again
     costs nothing; `?rewrite=true` (Write again) writes a new one.
     **Approval before posting** (`app/video_reviews.py`,
     `app/routers/video_reviews.py`, table `video_reviews`, created with
     `python -m scripts.create_video_reviews_table`): the person edits the
     caption and sends it for approval
     (`POST /videos/saved/{id}/submit-for-review`); Marketing (Marketing
     Head or Admin) reviews it on the Video approvals page, then the
     Director (Director or Admin), as for posts. Request changes needs a
     comment and sends the video back to draft; sending it again starts at
     Marketing. A reviewer may also review a video they saved or sent. The caption is
     locked while it is reviewed and once approved. Only then does Post on
     LinkedIn appear: it shows the approved caption to copy, and
     `mark-posted` (refused before the Director's approval) keeps it.
     **Schedule and Post now, as for approved posts**: an approved video is
     also listed on the Approved page (`GET /videos/approved`), and anyone
     can schedule it (`POST /videos/saved/{id}/schedule` with an IST time,
     `.../unschedule`; columns `saved_videos.scheduled_for`,
     `scheduled_by_id`, `due_notified_at`, added with
     `python -m scripts.add_video_schedule_columns`). The app still doesn't
     post by itself: when the time arrives, `app/scheduler.py` reminds
     whoever scheduled and saved it (once), and a person posts it and
     confirms with `mark-posted`, which tells whoever saved or sent it.
- **Scope judge (LLM as a judge)**: `scope_judge/scope.py` holds Dynatech's
  scope from the Marketing team (5 product pillars and their products, 4
  excluded areas: hardware, pure Microsoft 365 / Office consumer apps,
  Marketplace / procurement / partner programs, corporate news not tied to a
  product in scope). It also tells the judge that Dynatech does not sell
  Office or Microsoft 365 services: Word, Excel, PowerPoint, Outlook, Teams,
  Microsoft 365 Copilot and the Copilot app are never in scope on their own,
  and Copilot in an Office app is not Copilot Studio (`NOT_SOLD`).
  `scope_judge/judge.py` asks the model, in one call for
  all items, whether each one is in scope, with pillar, products, excluded
  area and a reason (forced function call, strict schema, one retry if the
  format breaks). Products can only be names from Marketing's list, and an
  item is in scope only with a pillar, at least one listed product and no
  excluded area. It is fail-closed: no clear "in scope" answer means out of
  scope, and a title naming an excluded word is always out of scope. Used by
  the Video Agent for every video and by the Research Agent for every topic
  (it asks for 3 spare topics so dropped ones can be replaced; dropped topics
  come back as `judged_out`).
- **Research Agent process log**: every research run, also when it returns
  today's cached result, writes a step-by-step log to
  `backend/research_agent_logs/research_<time>_<industry>.log`:
  each blog source read (articles, newest date, time), how many articles
  reach the model and why others were left out, the model's instructions
  (once), input and raw answer, broken rules and the retry, the scope
  judge's input and verdicts, the final topics with their
  sources, the result and timings. The run's `log_file` names it (shown on
  the Research Agent page and stored in the run's `audit_log` entry). The
  folder is git-ignored; old logs are kept until deleted by hand. The log
  module (`research_agent/trace.py`) keeps each run's lines in its own file,
  so a research run and a Video Agent run at the same time don't mix.
- **LangSmith tracing (Research Agent, optional)**: with
  `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` in `backend/.env` (a
  "Tracing Only" key is enough; optional `LANGSMITH_PROJECT`, default
  "Marketing Agent - Research Agent"), every research run is one trace in
  LangSmith: *Research Agent run* (what was asked, the result) with the steps
  *Read blog sources*, *Choose articles*, *Write topics*, *Scope judge*,
  *More sources* (its search, the pages read, the matcher) and *Web search*
  (its search, the pages read, and the web topics'
  own Write topics / Scope judge), each model call nested in its step with
  its instructions, input, answer, tokens and time
  (`research_agent/ls_tracing.py`). Only the model calls and short step
  summaries are sent, never the configuration or keys. The process log names
  the trace id, and the trace's metadata names the process log. A LangSmith
  problem (no network, expired key) is logged and the run goes on untraced.
  Traces are sent in the background; the CLI waits for them before it exits.
  Without the two settings nothing is sent. The Video Agent is not traced,
  and the tests always switch tracing off (`conftest.py`).
- **Uploaded file sources**: `POST /sources/upload` accepts any file. An xlsx
  matching the known bulk format (`app/sources_import.py`, same sheets as
  `Social Media Repository.xlsx`) is imported as many `sources` rows at once;
  anything else (PDF, Word, text, or a differently-shaped spreadsheet) is
  stored under `backend/data/uploads/` and registered as a single `sources`
  row with `source_type="upload"`. The Research Agent reads its text directly
  (`research_agent/fetchers/file_fetcher.py`) and treats the whole document as
  one candidate, since it's one piece of content rather than a feed of many.
- **Own topics**: `POST /topics/own` lets a user submit their own topic text,
  bypassing research entirely, per the architecture's "Own topic" flow. If no
  caption/short_brief is given, one is generated from the topic name alone
  (grounded only in what the user wrote - no invented facts). Saved straight
  into `topics` with `is_own_topic=true`; `research_run_id`/`rank` are left
  null since it isn't part of a ranked list.
- **Failure notifications**: a failed research run now calls `app/notifier.py`
  - it always records a row in `notifications`, and also emails a configured
  recipient (`NOTIFY_RECIPIENT_EMAIL` + `SMTP_*` in `.env`) if those are set.
  Without them, the failure is still visible in the database, just not
  emailed - nothing in the pipeline depends on email actually being
  configured.

## Database

`DATABASE_URL` in `backend/.env` currently points at a **shared Azure
Database for PostgreSQL Flexible Server** (`marketing_agent_db` on
`sam-tak-dyna-dtdocu-22-sql-post-db-1357.postgres.database.azure.com`) rather
than the local portable instance - that server hosts other teams' databases
too (`docupilot_db`, `finance_agent`, etc. alongside ours), so only ever
operate within `marketing_agent_db`. The connection requires `sslmode=require`
(already in the URL). The local portable Postgres (below) still works and is
kept as a fallback - its connection string is commented out directly above
the Azure one in `.env`; swap the comment to go back to it, no code changes
needed either way.

## One-time setup (local Postgres - optional, kept as a fallback)

### 1. Start PostgreSQL

A portable PostgreSQL 17 was installed under `backend/pg/` (binaries + a
`data` directory) - no Windows service, no admin rights needed. It listens on
`127.0.0.1:5433` (not the default 5432, to avoid clashing with any other local
Postgres).

```
cd backend
./pg/bin/pg_ctl.exe -D pg/data -l pg/logfile.log start
./pg/bin/pg_ctl.exe -D pg/data stop      # when you're done
```

The database, role and password were already created; the connection string
is in `backend/.env` as `DATABASE_URL` (gitignored - never commit it). If you
ever need to recreate everything from scratch:

```
./pg/bin/initdb.exe -D pg/data -U marketing_agent --pwfile=<a file with one line: the password> -E UTF8 --locale=C
# then edit pg/data/postgresql.conf -> port = 5433
# and pg/data/pg_hba.conf -> change the two "host ... 127.0.0.1/32" / "::1/128" lines from trust to scram-sha-256
./pg/bin/pg_ctl.exe -D pg/data -l pg/logfile.log start
./pg/bin/createdb.exe -h 127.0.0.1 -p 5433 -U marketing_agent marketing_agent
```

### 2. Install dependencies, create schema, import sources

```
python -m pip install -r requirements.txt
copy .env.example .env   # already done in this repo checkout; fill in Foundry + DB creds for a fresh machine
python -m app.db.init_db                     # creates all 16 tables, seeds industries (IT) and platforms (LinkedIn on)
python -m scripts.import_sources_from_xlsx   # loads Social Media Repository.xlsx into the `sources` table
```

## Microsoft sign-in

People can sign in with their Dynatech Microsoft account (Entra ID) as well as with an email and password.

How it works:

- The browser signs in with MSAL, using a redirect, the authorization code flow and PKCE. There is no client secret.
- It sends Microsoft's ID token once to `POST /auth/microsoft`.
- `app/entra.py` checks the token: the signature against Microsoft's published keys, the issuer and tenant, the audience (our client ID), the expiry, and that the email ends in an allowed domain.
- The router finds the person by email, or adds them as a **User** on their first sign-in; an Admin can then change the role on the Security roles page.
- Someone who already has a password account with the same email is the same person, and keeps their role.
- After that the app's usual sign-in token is used, exactly as for a password sign-in.

One-time setup in the Microsoft Entra admin center, under **App registrations**:

1. **New registration**. Name it Marketing Agent and choose **Accounts in this organizational directory only (single tenant)**.
2. **Redirect URI**: platform **Single-page application**, address `http://localhost:5173/login`. Add the production address when the app is hosted.
3. Copy the **Application (client) ID** and the **Directory (tenant) ID** from **Overview**. Neither is a secret.
4. **API permissions**: Microsoft Graph `User.Read` (delegated) is there by default, and sign-in also asks for `openid`, `profile` and `email`. If the tenant blocks user consent, a tenant admin grants consent once.
5. Put the two IDs in `backend/.env` (`ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`) and in `frontend/.env` (`VITE_ENTRA_TENANT_ID`, `VITE_ENTRA_CLIENT_ID`).
6. Restart both servers.

Until both IDs are set, the Microsoft button is hidden and `POST /auth/microsoft` answers 503. `ENTRA_ALLOWED_DOMAINS` (comma-separated, default `dynatechconsultancy.com`) sets which email domains may sign in.

## LinkedIn posting

The app can publish approved posts to LinkedIn itself, through LinkedIn's Community Management API. Every setting lives in `backend/.env`; nothing is typed into the app. `app/linkedin.py` reads them, and the Admin page shows whether the app can post now (`GET /linkedin/status`).

Where posts go:

- **`LINKEDIN_ORGANIZATION_ID` empty:** to the personal profile of whoever made the token. The app asks LinkedIn whose token it is (`/v2/me`), so no profile ID is needed. The token needs the scopes `w_member_social` and `r_basicprofile`. (`openid`/`profile` can't be used: LinkedIn lets the Community Management API be the only product on its app, so Sign In with LinkedIn using OpenID Connect can't be added.)
- **`LINKEDIN_ORGANIZATION_ID` set** to a company page's number (from `linkedin.com/company/<number>/admin`): to that page. The token needs `w_organization_social` and `r_organization_social`, and must be made by an admin of the page.

One-time setup:

1. In the LinkedIn developer portal, open **OAuth token tools → Token generator** (`linkedin.com/developers/tools/oauth/token-generator`).
2. Choose the app, tick the scopes above, and sign in as the profile's owner (or a page admin). The app posts as whoever signs in. If the generator asks for a redirect URL, add `https://www.linkedin.com/developers/tools/oauth/redirect` on the app's Auth tab.
3. Put the token in `LINKEDIN_ACCESS_TOKEN`, and the app's **Client ID** and **Client Secret** (Auth tab) in `LINKEDIN_CLIENT_ID` and `LINKEDIN_CLIENT_SECRET`. They are used only to ask LinkedIn when the token expires.
4. Restart the backend. The Admin page should say **Ready**.

The token lasts 60 days. The Admin page warns from 7 days before it expires; then make a new one, put it in `.env` and restart. `LINKEDIN_API_VERSION` (default `202611`) sets the `Linkedin-Version` header. The token and the secret are never logged or sent to the browser.

Who does what:

- **Anyone signed in** can publish an approved post (`POST /linkedin/posts/{id}/publish`, after a "Post on LinkedIn now?" question in the app) or schedule it; at its time the scheduler publishes it by itself (`app/scheduler.py`).
- **Marketing Head, Director and Admin** can take a posted post off LinkedIn again (`POST /linkedin/posts/{id}/remove`, `DELETE /rest/posts/<urn>` at LinkedIn). It goes back to **Ready to post**. A post someone posted by hand, with no ID the app can delete it by, only moves back (`app_only`); they delete it on LinkedIn themselves.
- Deleting a post in the app: anyone, while it isn't on LinkedIn. One that is on LinkedIn only those three roles can delete, and the app deletes it on LinkedIn first.

Saved videos work the same way once the Director approved their caption (`app/linkedin_video_posting.py`):

- **Publish:** `POST /videos/saved/{id}/publish` starts it and answers at once, because the upload and LinkedIn's processing take minutes. The upload runs in a background thread through LinkedIn's Videos API (`/rest/videos`: initialize, upload the parts, finalize, wait until it's processed), then the post is created with the approved caption and the video's title. `GET /videos/saved/{id}/publish` says how it's going. Each try is a row in `video_post_attempts`. A try still Sending after 20 minutes (the app restarted part-way) counts as unknown: someone checks LinkedIn before trying again. Subtitles and a thumbnail are not uploaded.
- **Schedule:** at its time the scheduler starts the same upload. When it can't, or LinkedIn refuses, whoever scheduled and saved it get the reminder with the reason.
- **Remove and delete:** `POST /videos/saved/{id}/remove-from-linkedin` (the three roles) and deleting a saved video follow the post rules above. A video being posted right now can't be deleted.
- **Dropped connections:** calls that are safe to repeat (profile, starting and finishing the upload, each part, the status checks, deleting) are tried up to 3 times. Creating the post is repeated only when the connection never opened.
- **Step timings:** how long the upload, LinkedIn's processing and creating the post took is kept with the try's audit row (`timings`, seconds) and shown in the Activity log ("Took 7 min 28 s: upload …"). The backend's terminal shows a timestamped line per step and per part as it runs (`app/main.py` turns these on for the LinkedIn modules only).
- LinkedIn's limits: an MP4 of 75 KB to 500 MB, 3 seconds to 30 minutes long. The developer app's Community Management API product must list `/rest/videos`.
- Database: `scripts/add_linkedin_video_posting.py` added `saved_videos.platform_post_id`, the `video_post_attempts` table and an index on `audit_log(created_at)`. It was run on the shared database on 22 Dec 2026.

## Activity log

Admins see who signed in (and who failed to: the email typed, the reason and the address it came from, never the password) and who posted, scheduled, removed or deleted what and when, on the **Activity log** page (`GET /admin/activity`, `app/activity.py`). It reads the `audit_log` table, which the routers write to.

## Run

### CLI (direct, no API)

```
python -m research_agent --industry IT
python -m research_agent --industry IT --refresh   # ignore today's cache and re-research
python -m research_agent --industry IT --json
```

### API

```
python -m uvicorn app.main:app --reload --port 8000
```

- `GET /health`
- `POST /research/run?industry=IT&refresh=false&topics_per_run=10` - runs (or
  reuses a matching cached run) research, returns the topics, logs a `jobs`
  row and an `audit_log` entry. `topics_per_run` is optional (1-50, default
  from server config) - a cache hit only counts if a prior run today asked
  for the same count.
- `GET /research/topics?industry=IT&topics_per_run=10` - reads today's cached
  topics only (404 if no matching run has happened yet today).
  `topics_per_run` is optional here too - omit it to get the latest run
  regardless of count. Runs saved by the earlier, removed version of the
  Research Agent are never returned here (nor as the last good run when a
  run fails); their topics stay on the Topics page.
- `POST /sources/upload` (multipart: `file`, `industry`, optional `category`/
  `note`) - bulk-imports a matching xlsx, or stores+registers any other file
- `GET /sources?industry=IT` - lists current sources
- `POST /topics/own` (JSON: `industry`, `topic_name`, optional `caption`/
  `short_brief`/`source_link`/`author_name`) - saves a user-typed topic
- `GET /topics?industry=IT&source_type=&is_own_topic=&min_score=&date_from=&date_to=&search=&limit=&offset=`
  - filterable, paginated listing across every topic ever generated
- `POST /content/generate` (JSON: `topic_ids: [int]`, optional `platform`
  default `LinkedIn`, optional `version_count`) - Content Agent: for each
  topic, writes several distinct post versions (caption, hashtags, image
  text, post description), persists a `posts`/`post_platforms`/
  `post_versions` row set, and returns the versions. Best-effort per topic -
  one failing topic_id doesn't stop the others; each result item has its own
  `ok`/`error`.
  - **Marketing's guidelines (since 21 Dec 2026, `Guidelines/DynaTech LinkedIn
    Content Guidelines.docx`)**: a one-pager is a Title, a Subtitle, an
    Introduction (`graphic.intro`, 2 to 3 sentences), Section 1 (5 or 6 items
    shown with an icon) and Section 2 (5 or 6 items shown with a bold label),
    each item "Title: one line", and a Footer (`cta_line`, plus
    `dynatechconsultancy.com` added in code). The caption: a hook of about
    12 words at most, 2 to 3 short paragraphs (what is new, why it matters),
    a close with a simple question or a soft call to action, no bullets, no
    source link (it can go in the post's first comment), 3 to 5 broad
    hashtags (a tag naming another platform or a competitor is dropped).
    General rules checked in code: the words we avoid and US English
    spelling; the prompt also keeps customer and people's names out and asks
    for the preview or release status when the main source gives one. The
    post page labels every line of the image text with where it goes.
  - **Marketing's review of the improved one-pagers (21 Dec 2026)**, each
    point also checked in code and sent back once like the other rules:
    Section 1 is either today's challenges (never a benefit or advice; a
    challenges heading with an item like "No warehouse rebuilds" or "Keep
    ... in Git" is sent back) or the key capabilities, and Section 2 holds
    outcomes only (never a preview status, a limit, future plans or a step); 5 or 6
    items a section, 4 only when `missing_info` says "Source gives only N
    distinct points."; plain words for business readers (a short list of
    developer terms such as CLI, azd, notebooks, Spark, Delta tables or
    credential vending is sent back unless the product's or topic's name
    uses it); no other company's platform (`scope_judge.scope.OTHER_PLATFORMS`:
    AWS, Google, BigQuery, Salesforce, SAP, Snowflake, ... - "Azure
    Databricks" is Microsoft's) in the caption, the image text, the picture
    brief, `product_name`, edited captions or video captions, and the
    Research agent leaves out a topic whose main subject is another
    platform; the hook follows an angle and never reads like a label (no
    brackets or release status, not the Title again); and each version gets
    its own hook angle, caption close and footer style, turning with the
    topic's id (one research run's topics have consecutive ids, so their posts
    spread evenly), so "Let's talk" is one close in five and never in both the
    caption and the footer, or in two versions of a post. Also sent back: a
    Section 2 item whose title is a step ("Test and approve") rather than an
    outcome ("No blind rollouts"), a line copied from the prompt's examples
    or a hook that keeps an example's sentence with a few words swapped ("The
    most costly outage is the one you didn't predict."), advice or "pain
    point" talk under a challenges heading, and a close or footer that is only
    "Connect with us to get started." or another fixed ending.
  - **The one-pager image (since 21 Dec 2026, `visual_agent/one_pager.py`)**:
    a version in this structure gets a full 1080 x 1350 page instead of the
    post design: the logo lockup, the Title (the product it names in Curious
    Blue) and the Subtitle beside the hero picture, the Introduction on a
    gradient card, Section 1 as a grid of icon items, Section 2 as two columns
    of check-marked items, and a "Next Step" footer with the call to action and
    the website. The Content agent picks each Section 1 item's icon from a
    fixed list (`graphic.sections[0].icons`, Tabler's outline icons in
    `assets/icons/`, copied by `python -m scripts.update_icons`); an item with
    no pick gets one from its words. Each image gets a colour theme (blue,
    violet or indigo) the post's other images don't use. The text is as large
    as the page allows (120% down to 72%, body text never under 14 px), the
    spare room is spread evenly, and items are left out (never below 3 a
    section, logged) only when nothing else fits. Every part is a layer the
    canvas window can move, resize or delete. One-pagers made before 21 Dec
    (four sections, no introduction) keep the post design.
  - **Citations (since 15 Dec 2026, `content_agent/citations.py`)**: the agent
    reads every article the topic is built from (up to 5, main one first, all
    at once), numbered as on the Topics page (a video's transcript is its
    text; a topic added by hand also counts its own typed text). For every
    sentence of the caption and every line of the text on the image it names
    the sources it took a fact from and the exact words taken; code checks each
    quote is really in that source (a quote found in another source is moved
    there; a quote found in none asks the model once more, then shows as an
    unverified claim). Each line is `sourced`, `own_words`, `unconfirmed` or,
    after a hand edit, `edited`. Regenerate and Edit with AI cite too (the AI
    edit cites the caption it rewrites; the unchanged image text keeps its
    citations); a hand edit keeps the citations of the lines it did not
    change. Kept in `audit_log` (action `version_citations`, entity
    `post_version`; no table change) and returned by `GET /content/posts/{id}`
    as each version's `sources` and `citations`; the post page shows them
    under "Sources". Pages that refuse automated readers (the Fabric community
    blog answers 403) keep only their title and the topic's quotes from them.
- `GET /content/posts?topic_id=&industry=` - lists posts (status + per-platform
  status, and per platform the versions requested or in review with their own
  status: each is its own card on the Content board, "<topic> V2"; no version text)
- `GET /content/posts/{id}` - one post's full detail, including every
  version's text and review status for every platform
- **Review workflow, per version** (`app/workflow.py`): each version goes
  Drafting -> Awaiting approval -> Marketing approval -> Director approval on
  its own, so several versions of one post can be requested and reviewed side
  by side; a reviewer who sends one back sends only that version back. The
  post's own status is the furthest any of its versions has got. Once the
  Director approves a version the post is Ready to post (then Scheduled /
  Posted). For now a post keeps one approved version per platform: while one
  is approved, requesting or approving another is refused with the reason
  (sending it back still works).
  - `POST /content/posts/{id}/choose-version` (JSON: `platform`,
    `version_number`) - requests that version for approval, or takes the
    request back while it hasn't been submitted
  - `POST /content/posts/{id}/submit-for-review` - sends a requested version to
    Marketing; `POST /content/approval-requests/{id}/approve` and `/reject`
    move it on or send it back with a comment

CORS is wide open (`allow_origins=["*"]`) for now so a frontend on any
localhost port can call this API while it's being built - tighten this in
`app/main.py` once a real frontend origin exists.

## Tests

```
python -m pytest tests/ -q
```

Covers the grounding guarantee in `llm_client.py`: a model response can only
reference a real fetched candidate, and an out-of-range/invalid index is
dropped rather than trusted. (DB-backed code isn't unit-tested yet - it was
verified by hand against the real local Postgres instance.)

## Known limitations (first version)

- Only the IT industry has real sources; other industries return "no sources
  configured" until rows are added to the `sources`/`industries` tables (via
  the import script or directly) for them.
- Now pointed at a shared Azure Database for PostgreSQL server instead of the
  local portable instance - see the "Database" section above. Every DB call
  now goes over the network instead of localhost, so pipeline runs take
  noticeably longer than before (no functional change, just latency).
- Jobs run synchronously inside the API request. Fine for Research (seconds);
  will need a real polling worker (`FOR UPDATE SKIP LOCKED`, as the
  architecture describes) once Content/Visual/Publisher jobs take longer.
- A subtitle fetch that fails for environmental reasons (blocked, timeout,
  YouTube changing its page structure) is never treated as "no subtitles":
  the judge then reads the title and YouTube description for that video.
  Only the video's length and the judge's verdict are permanent decisions.
- E-books (LinkedIn showcase pages) are tracked as sources but never
  auto-fetched, matching the architecture's own LinkedIn-scraping prohibition;
  they need to be uploaded as PDFs or added as links some other way.
- Content Agent doesn't read a company voice guide yet (the `assets` table
  has an `asset_type="voice_guide"` row shape ready for it, but there's no
  upload endpoint/UI yet) - it still generates grounded, platform-tone-aware
  copy without it, just without that extra style input.
- Content Agent only goes as far as "pick a version -> Approved"; Image
  prompt, Visual agent, Edit/Enhance, and the Marketing/director review and
  approval chain are later build-order phases, not implemented yet.
