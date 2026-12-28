"""FastAPI entry point: the one API the browser/future web app talks to.

Run with: python -m uvicorn app.main:app --reload --port 8000
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from agent.loop import fail_interrupted_runs
from app import scheduler, video_saves
from app.routers import (
    admin,
    assets,
    assistant,
    auth,
    content,
    content_rules,
    linkedin,
    notifications,
    research,
    reviews,
    sources,
    topics,
    video_reviews,
    videos,
)


def _show_linkedin_steps() -> None:
    """Posting on LinkedIn writes a line per step in this terminal, with the time (how long the upload, LinkedIn's
    processing and the post took, and any retries), so a slow or failed post can be traced. Only the LinkedIn modules;
    no token, and no upload link's signature, is ever logged."""
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S"))
    for name in ("app.linkedin", "app.linkedin_video_posting"):
        log = logging.getLogger(name)
        if not log.handlers:
            log.addHandler(handler)
            log.setLevel(logging.INFO)
            log.propagate = False


_show_linkedin_steps()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    video_saves.fail_interrupted_saves()  # video downloads cut off by a restart can be saved again
    try:
        fail_interrupted_runs()  # Assistant replies cut off by a restart show as interrupted, not as still running
    except Exception:  # noqa: BLE001 - the Assistant's tables are not created yet (python -m scripts.create_agent_tables)
        logging.getLogger(__name__).warning("Assistant tables missing: run python -m scripts.create_agent_tables")
    stop_reminders = scheduler.start()  # reminds people when a scheduled post is due
    try:
        yield
    finally:
        stop_reminders.set()


app = FastAPI(title="Marketing Agent API", version="0.1.0", lifespan=lifespan)

# Permissive for local development so a frontend on any localhost port can
# call this API while it's being built; tighten to the real frontend origin
# once one exists.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(research.router)
app.include_router(sources.router)
app.include_router(topics.router)
app.include_router(videos.router)
app.include_router(video_reviews.router)
app.include_router(reviews.router)
app.include_router(content_rules.router)  # before content's routes, so /content/rules is never read as a post path
app.include_router(content.router)
app.include_router(assets.router)
app.include_router(admin.router)
app.include_router(notifications.router)
app.include_router(linkedin.router)
app.include_router(assistant.router)


@app.get("/")
def root() -> dict:
    return {"message": "Marketing Agent Backend Running","status": "ok"}


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
