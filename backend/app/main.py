"""FastAPI entry point: the one API the browser/future web app talks to.

Run with: python -m uvicorn app.main:app --reload --port 8000
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.routers import admin, assets, auth, content, notifications, research, sources, topics

app = FastAPI(title="Marketing Agent API", version="0.1.0")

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
app.include_router(content.router)
app.include_router(assets.router)
app.include_router(admin.router)
app.include_router(notifications.router)


@app.get("/")
def root() -> dict:
    return {"message": "Marketing Agent Backend Running","status": "ok"}


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
