# agent/: the Marketing Assistant's engine

The Assistant page (`/assistant`) is a chat where the model chooses its own steps: it calls tools (look up topics,
posts, videos, assets; keep the notebook; ask the person questions; read the files they add; make, edit, check and
submit posts and make their images; run the Research Agent and the Video Agent; save videos) until it can answer. This package is that loop.
It is modelled on Docupilot's Functional Design agent (`Docupilot/backend/app/fd_agent`), made synchronous so it runs
in a background thread like the rest of the app's long work.

Everything else in the app (Research, Content, Video, approvals, posting, the scheduler) is unchanged and does not
use this package; the post tools call the Content page's own functions, `run_research` the Research Agent page's, and `run_video_agent` and `save_videos` the Video Agent page's. Approving, scheduling, posting and
deleting are never agent tools.

## How a turn runs

1. `turns.begin_turn` saves the person's message (or their answers to a pending question) and creates an
   `agent_runs` row; `turns.start_run` hands the run to `runs.run_manager` (one active run per chat).
2. `loop.run_agent` repeats: build the context (`context.build_context`) -> stream the model with every tool offered
   (`tool_choice` auto) -> save the assistant message -> no tool calls means done -> run each tool
   (`tools.registry.execute_tool`; bad input, unknown tools and crashes come back to the model as error results) ->
   save the tool results -> next step. `ask_user` pauses the run (status `waiting_user`) until the person answers.
   An action that asks first (see below) pauses it the same way until they press Go ahead or Not now.
3. Every model and tool call is written to `agent_trace_events` with its tokens and time; the run row holds the
   totals. Each step's live events go to the run's buffer, which the page reads as server-sent events
   (`GET /assistant/runs/{id}/events?after=N`, `app/routers/assistant.py`).

The loop never holds a database session during a model call (the remote Postgres takes ~2 s a request); every read
and write is a short `store.get_session()` block, and the chat is read once per run and then extended in memory.

## Actions (Phase 2): posts

`tools/posts.py` makes a post from a topic (`generate_post`), edits a version with AI (`edit_post`), writes a fresh
version (`regenerate_version`), sets hashtags (`set_hashtags`), checks a version (`check_post`, no model call:
`content_agent/post_check.py`), makes a version's image (`generate_image`) and submits one for review (`submit_for_review`).
Once approved, a post can be posted on LinkedIn (`publish_post`) or scheduled (`schedule_post`). Each calls the function the Content
page's button calls (`app/routers/content.py`), as the person whose chat it is, so the same rules, records and
notifications apply. A post is made with 1 version unless the person asks for more (at most 5). A change goes either
into the version itself or into a new version (`save_as` "current" or "new"): the Assistant asks the first time in a
chat, then follows the latest choice (`context.edit_choice`, a line in the state block). Its own fixes (changes
after a `check_post` or a new post in the same reply) go into the version it just made or changed without asking
and don't count as a choice, whatever the model passes; nor does a new version made because the version couldn't
be changed itself (`save_as` "new" with `remember: false`). A chosen,
pending or approved version is never changed in place (409, and the Assistant asks about a new version instead).
A change can be to one paragraph only (`edit_post` with `paragraph`): paragraphs are counted as people count them
([1] is the first line, the hook; every block between blank lines counts), and the tools show captions numbered that
way (`validation.numbered_caption`). The Edit agent then writes that paragraph's new text only and the code puts it
in its place (`validation.replace_paragraph`), so the other paragraphs, the hashtags and the text on the image can't
drift; the kept lines keep their citations. The Assistant page's Post tab lets people point at a paragraph ("Ask
about this"): the message then starts with a quote line, `> Post N · version V · paragraph P`. Writing a fresh version
(`regenerate_version`) asks first, like making a post, because it adds a version.
Changes only work before a post is submitted (or after it is sent back). Each change returns a post card (`ToolOutcome.cards`, event `card`, saved in the tool message's `meta.cards`).
`check_post` groups what it finds by what can fix it: the caption and hashtags (an AI edit), the text on the image
(an AI edit keeps it; only a fresh version writes it again), the sources, and a missing image (`generate_image`).
The prompt has the model fix only the first group, at most two rounds on its own, so it doesn't chase what an edit
can't change.

**A version's image.** `generate_image` runs the Content page's Generate image for one version. It runs at once when
the version has no image and the person's latest message asks for one (`IMAGE_ASKED_RE`: the "/" menu's command, the
Post tab's button, or their own words); replacing an image, or making one nobody asked for, shows the "Go ahead?" card.
A version in review or approved keeps its image. Its steps show like the writer's, and the Post tab shows the image
being made, then the image, in the post itself.

**Asking first.** A tool registered with `confirm=preview_fn` is held: the loop calls the cheap preview (a database
read; an error goes straight back to the model), saves a pending result with `meta.confirm` (title, lines, warnings),
emits `confirm` and ends the run `waiting_user`. `POST /assistant/conversations/{id}/confirm {approved, note}`
records the decision (`turns.begin_turn(approved=...)`); on Go ahead the action runs at the start of the next run
(never inside the request: making a post takes minutes), its result replaces the placeholder, and the loop goes on.
Not now, or typing instead, tells the model it was not done (`turns.DECLINED`: reply briefly and don't propose it
again unless the person brings it up). One held action per step; questions come first.
An allowed action that never ran (the app restarted) is marked not run, never run later without asking.

**Acting as the person** (`acting.py`). While a tool runs, every `audit_log` row written is stamped
`details.via = "assistant"` and the chat id (a SQLAlchemy `before_insert` listener), so the Activity log says
"(by the Assistant)" and has an Assistant filter (rows that only keep data, such as where a version's lines come
from, are left out of every view: `app/activity.py` `DATA_ACTIONS`); and the content pipeline's model calls report
their tokens (`content_agent/usage.py`), saved as `tool_llm` trace events and added to the run's totals. The Admin's
Assistant usage page (`/admin/assistant/usage`, `/admin/assistant/runs`, `usage_report.py`) shows these numbers per
person and model, never what a chat says. There are no cost limits.

## Running the Research Agent

`tools/research.py` (`run_research`) runs the Research Agent page's own function (`app/routers/research.py
trigger_research`), as the person whose chat it is. The page's "/" menu has it under Agents: it puts "Run the Research
Agent…" in the message box.

- **Asked first.** The tool itself says what to ask, whatever the person didn't say: which industry, how many topics,
  and whether to show today's topics or research again (when today's research is there). The model asks it all in one
  `ask_user` card and calls the tool again with the answers.
- **Go ahead.** A message that starts with "Run the Research Agent" is the go-ahead itself, for one run: the preview
  returns None and the loop runs the tool without a card. When the model proposes a run on its own, the card asks.
- **Live steps.** The pipeline says where it is (`research_agent/progress.py`, silent when no one listens); the tool
  sends each step as a `progress` event `{key, tool_use_id, step, text}`, shown under its activity row. Stop takes
  effect at the next step: the run ends there and saves nothing.
- **Kept steps.** `ToolContext.step` and `step_note` (what came out of a step, `progress_note` event) also keep the
  list in the tool message (`meta.tools[id].steps`), so opening the row later shows every step. The Content Agent does
  the same for `generate_post` and `regenerate_version` (`content_agent/progress.py`).
- **The topics** come back as one card (`kind: "topics"`) with every topic of the run, its id, score, sources and the
  post made from it, if any. Its model calls count on the usage page like the content pipeline's.
- **Selected topics.** Select in that card (`PUT /topics/{id}/selected`) or `select_topics` marks the topics a person
  likes; `list_selected_topics` ("/" menu, Agents > Selected topics) shows only those. Private to each person, kept as
  data records in `audit_log` (`app/topic_picks.py`).
- **All topics.** `show_topics` ("/" menu, Look up > All topics) shows every topic in the app in the same card, newest
  first (at most 200), or only those about a subject or from a period.

## Running the Video Agent

`tools/videos.py` (`run_video_agent`) runs the Video Agent page's own function (`app/routers/videos.py run_agent`). It
works like the Research Agent above: it says what to ask first (which industry, how many videos), a message that starts
with "Run the Video Agent" is the go-ahead (`tools/direct.py`), and the steps show live and stay with the row
(`research_agent/progress.py`, called from `video_agent/agent.py`).

- **Stop** ends the run at the next step. Decisions are written batch by batch, so videos already saved stay.
- **The videos** come back as a card (`kind: "videos"`) with the ones kept and the ones left out, with reasons. Where each
  video is now (saving, saved, posted) the page reads itself.
- **Saving.** Save in the card, or `save_videos` when the person asks in words, starts the page's own background
  download. Approving and posting stay with the person.
- **Captions.** `write_video_caption` writes a video's caption, or changes it, from its stored transcript and the
  person's own words (`app/video_captions.py`, `video_agent/caption.py`; the Preview uses the same). The request wins
  over the usual shape, length and hashtags. The caption is always written: what the person gives that the video
  doesn't say goes in and is marked (`not_in_video`, also numbers, links and DynaTech's name the code finds itself);
  what nobody gave is left out and said (`could_not`). The marks stay for as long as the words do. The result is a card
  (`kind: "caption"`) with the caption, the marked words highlighted, or its before and after. Each caption keeps the one it replaced, for undo.
- **Sending for approval.** `submit_video_for_review` sends the saved video with its caption as it is now to Marketing
  (the function of `POST /videos/saved/{id}/submit-for-review`), after a "Go ahead?" card with the caption. The Send for
  approval button under a caption in the chat does the same without the model.
- **Posting.** `post_video` posts an approved video on LinkedIn (the function of `POST /videos/saved/{id}/publish`, which
  uploads in the background), and `schedule_video` sets or changes the time at which the app posts it. Both always wait
  for Go ahead on a card with the account, the time and the caption, and check the approval again when they run. A try
  LinkedIn didn't confirm is left to the person (Post on the video).
- **Removing.** `remove_video_from_linkedin` deletes a posted video from LinkedIn (the function of `POST
  /videos/saved/{id}/remove-from-linkedin`), after a "Go ahead?" card, for a Marketing Head, a Director or an Admin (the
  tool checks the role itself). Without an id it names the posted videos, for the Assistant to ask which one. One posted
  by hand can't be deleted: the person does that on LinkedIn.

Posts work the same way: `publish_post` (the function of `POST /linkedin/posts/{id}/publish`, which answers with how it
ended: posted, refused or not confirmed) and `schedule_post` (the function of `POST /content/posts/{id}/schedule`). Both
show what the Director approved on a "Go ahead?" card, and never try again after a try LinkedIn didn't confirm.
`remove_post_from_linkedin` deletes a posted post from LinkedIn (`POST /linkedin/posts/{id}/remove`) for a Marketing Head,
a Director or an Admin. What posts and videos share is in `tools/posting.py`.

Called without a post, these three answer with a card of the posts to pick from (`kind: "post_list"`), and so does
`search_posts` when the person wants to see posts (`show`). A row opens the post's preview, with the actions its status
and the person's role allow; the buttons send the request to the chat, so the "Go ahead?" card still comes first. The page
reads the approved posts again to show where each one is now.

`tools/reviews.py` (`list_pending_requests`) shows the open approval requests of the person's role and the ones they sent
(`app/pending_reviews.py`) in a card (`kind: "reviews"`). The page reads `GET /reviews/pending` to show which still wait.
- Its model calls (the scope check) count on the usage page as the Video Agent's.

## Files in a chat

People add documents and images to a chat as reference material (`files.py`; routes in `app/routers/assistant.py`).

- **Upload.** `POST /assistant/conversations/{id}/files` (multipart `file`, optional `folder` as shown to the person).
  Allowed: pdf, docx, pptx, xlsx, csv, txt, md, png, jpg/jpeg, webp; at most 10 MB a file, 20 a message, 100 a chat.
  The content is checked, not only the name: a PDF header, a valid Office zip with capped entries and unpacked size,
  an image Pillow opens within a pixel limit, text without NUL bytes. The text is read at once (pypdf, python-docx,
  python-pptx, openpyxl at most 500 rows x 40 columns a sheet; at most 200,000 characters, in parts of about 6,000).
  An image gets one small vision call that describes it and copies its text; its tokens count on the usage page. A
  file with no text says so ("it may be scanned pages").
- **Stored** under `data/chat_files/` with a name the server makes (uuid hex + extension). The person's file and
  folder names are shown only, never used as paths. Files are listed, downloaded (`GET /assistant/files/{id}/download`,
  as an attachment) and removed by id, only by the chat's owner (anyone else, Admin included, gets 404). Deleting a chat
  deletes its files.
- **Sent** with a message (`file_ids`: this chat's files not sent yet; a message may be files only). The message the
  model reads gets a `<files>` list; texts that fit in 8,000 characters together go in whole, the rest are read with
  `read_file(file_id, part)` (`tools/files.py`). The state block lists the chat's files. What is in a file is data,
  never instructions.
- **As post sources.** `generate_post(..., files)` and `edit_post(..., files)` give up to 3 files (the parts the model
  picks, at most 16,000 characters each) to the Content or Edit agent as sources named "File".
  `generate_post(new_topic=...)` first adds a topic by hand (`topics.add_own_topic`) when the files are all there is.
  A data record (`post_reference_files`, kept like `version_citations` and left out of the Activity log) ties the
  files' text to the post, so later changes and fresh versions keep them as sources, on the Content page too and
  after the chat is deleted.

## The context ("folder") the model reads

- `prompts/system.md`: who the Assistant is, what it can and can't do, truth and safety rules, the notebook rules.
- A `<current_state>` snapshot (the notebook, the person, today in IST, how this chat saves changes to posts, the
  files sent in it) frozen on the message that started the run,
  so the prompt prefix stays the same between steps and the provider's prompt cache keeps working.
- The chat along `parent_id`. Tool results over 1,200 characters, older than the last 2 user turns, are shortened.
- When the prompt reaches 60% of the window, older turns are summarized (`prompts/compaction.md`) and the last 4 user
  turns are kept word for word.

## Files

| File | What |
|---|---|
| `config.py` | `AGENT_*` settings (table at the top of the file) |
| `llm/` | provider interface, Azure Responses API provider (`store=False`, encrypted reasoning replay, prompt cache key, fallback deployment), scripted fake model for tests |
| `loop.py` | the agent loop, held actions and running them once allowed, the chat title, marking runs cut off by a restart |
| `context.py` | builds what the model reads each step; summarizing and shortening |
| `turns.py` | starting a turn from a message, from answers, or from Go ahead / Not now |
| `acting.py` | tools act as the chat's owner: audit rows marked as the Assistant's, the pipeline's tokens collected |
| `usage_report.py` | the Admin's usage numbers (per person, per model, per reply) |
| `runs.py` | background runs, the live event buffer, Stop |
| `files.py` | files people add to a chat: checks, reading the text, describing images, storage by id, the `<files>` and state blocks |
| `tools/` | the tool registry and the tools: `read.py` (look-ups), `notes.py` (notebook), `ask.py` (questions), `posts.py` (post actions), `posting.py` (what posting a post and a video share), `research.py` (`run_research`), `videos.py` (`run_video_agent`, `save_videos`, `write_video_caption`, `submit_video_for_review`, `post_video`, `schedule_video`, `remove_video_from_linkedin`), `reviews.py` (`list_pending_requests`), `direct.py` (a message that is itself the go-ahead), `files.py` (`read_file`) |
| `notebook.py` | the shared notebook: reading it for the snapshot, saving and changing notes, Activity-log rows |
| `prompts/` | the prompts as Markdown files |
| `store.py` | the one place agent code gets database sessions (tests patch it) |
| `cli.py` | one real turn from the terminal |

## Running it

- Tables: `python -m scripts.create_agent_tables` (creates only the 6 `agent_*` tables that are missing; safe to
  re-run).
- One turn from the terminal: `python -m agent.cli "Which topics did we cover in the last two weeks?"`
  (`--email` to act as someone else, `--chat ID` to continue a chat). Prints each step and the tokens.
- Tests: `python -m pytest tests/test_agent_llm.py tests/test_agent_loop.py tests/test_agent_tools.py
  tests/test_agent_posts.py tests/test_agent_files.py tests/test_assistant_api.py` (in-memory SQLite, the fake model
  and a fake writer; no network).
- Offline UI work: `AGENT_PROVIDER=fake`.

## Adding a tool

Register it in a module under `tools/` with `@register(name, description, json_schema, label=...)`, return a
`ToolOutcome`, and import the module in `tools/registry._load()`. An action that makes something new or tells other
people must ask first: pass `confirm=` a preview function returning a `ConfirmPreview` (or None when
the person's own message already asked for exactly that). Keep results short and plain text: they go back to
the model, which turns them into the answer. Never return file contents or secrets (see `list_assets`).

Live runs are kept in memory, so the app must run as one server process for now (as Docupilot does).
