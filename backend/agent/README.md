# agent/: the Marketing Assistant's engine

The Assistant page (`/assistant`) is a chat where the model chooses its own steps: it calls tools (look up topics,
posts, videos, assets; keep the notebook; ask the person questions) until it can answer. This package is that loop.
It is modelled on Docupilot's Functional Design agent (`Docupilot/backend/app/fd_agent`), made synchronous so it runs
in a background thread like the rest of the app's long work.

Everything else in the app (Research, Content, Video, approvals, posting, the scheduler) is unchanged and does not
use this package. Publishing and approving are never agent tools.

## How a turn runs

1. `turns.begin_turn` saves the person's message (or their answers to a pending question) and creates an
   `agent_runs` row; `turns.start_run` hands the run to `runs.run_manager` (one active run per chat).
2. `loop.run_agent` repeats: build the context (`context.build_context`) -> stream the model with every tool offered
   (`tool_choice` auto) -> save the assistant message -> no tool calls means done -> run each tool
   (`tools.registry.execute_tool`; bad input, unknown tools and crashes come back to the model as error results) ->
   save the tool results -> next step. `ask_user` pauses the run (status `waiting_user`) until the person answers.
3. Every model and tool call is written to `agent_trace_events` with its tokens and time; the run row holds the
   totals. Each step's live events go to the run's buffer, which the page reads as server-sent events
   (`GET /assistant/runs/{id}/events?after=N`, `app/routers/assistant.py`).

The loop never holds a database session during a model call (the remote Postgres takes ~2 s a request); every read
and write is a short `store.get_session()` block, and the chat is read once per run and then extended in memory.

## The context ("folder") the model reads

- `prompts/system.md`: who the Assistant is, what it can and can't do, truth and safety rules, the notebook rules.
- A `<current_state>` snapshot (the notebook, the person, today in IST) frozen on the message that started the run,
  so the prompt prefix stays the same between steps and the provider's prompt cache keeps working.
- The chat along `parent_id`. Tool results over 1,200 characters, older than the last 2 user turns, are shortened.
- When the prompt reaches 60% of the window, older turns are summarized (`prompts/compaction.md`) and the last 4 user
  turns are kept word for word.

## Files

| File | What |
|---|---|
| `config.py` | `AGENT_*` settings (table at the top of the file) |
| `llm/` | provider interface, Azure Responses API provider (`store=False`, encrypted reasoning replay, prompt cache key, fallback deployment), scripted fake model for tests |
| `loop.py` | the agent loop, the chat title, marking runs cut off by a restart |
| `context.py` | builds what the model reads each step; summarizing and shortening |
| `turns.py` | starting a turn from a message or from answers |
| `runs.py` | background runs, the live event buffer, Stop |
| `tools/` | the tool registry and the tools: `read.py` (look-ups), `notes.py` (notebook), `ask.py` (questions) |
| `notebook.py` | the shared notebook: reading it for the snapshot, saving and changing notes, Activity-log rows |
| `prompts/` | the prompts as Markdown files |
| `store.py` | the one place agent code gets database sessions (tests patch it) |
| `cli.py` | one real turn from the terminal |

## Running it

- Tables: `python -m scripts.create_agent_tables` (creates only the 5 `agent_*` tables; safe to re-run).
- One turn from the terminal: `python -m agent.cli "Which topics did we cover in the last two weeks?"`
  (`--email` to act as someone else, `--chat ID` to continue a chat). Prints each step and the tokens.
- Tests: `python -m pytest tests/test_agent_llm.py tests/test_agent_loop.py tests/test_agent_tools.py
  tests/test_assistant_api.py` (in-memory SQLite and the fake model; no network).
- Offline UI work: `AGENT_PROVIDER=fake`.

## Adding a tool

Register it in a module under `tools/` with `@register(name, description, json_schema, label=...)`, return a
`ToolOutcome`, and import the module in `tools/registry._load()`. Keep results short and plain text: they go back to
the model, which turns them into the answer. Never return file contents or secrets (see `list_assets`).

Live runs are kept in memory, so the app must run as one server process for now (as Docupilot does).
