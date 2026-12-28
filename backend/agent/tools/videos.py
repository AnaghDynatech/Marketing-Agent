"""Running the Video Agent from the chat, and saving the videos it finds.

run_video_agent is the Video Agent page's own run (app/routers/videos.py run_agent), as the person whose chat this is:
the same rules, records and kept videos. It takes a minute or two at most, in the reply's own background thread. Like
the Research Agent (agent/tools/research.py), it asks first for what the person didn't say (the industry and how many
videos), starts at once when their message asks for the run in so many words, and otherwise shows the "Go ahead?" card.
Stop ends it at the next step; videos it had already saved stay.

save_videos starts the page's own Save: the download runs in the background and the card in the chat follows it.

write_video_caption writes a video's LinkedIn caption from its stored transcript, or changes it, the way the person asks
in their own words (app/video_captions.py; the same caption as in the video's Preview). Sending it for approval and
posting stay with the person, in the Preview and on the Saved videos page.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException

from agent import store
from agent.acting import current_user
from agent.outcome import ToolOutcome
from agent.tools.direct import asked_directly
from agent.tools.registry import ConfirmPreview, ToolContext, obj, register
from app import video_captions
from app.db.models import Industry, SavedVideo, Source, Video
from content_agent import progress as writing
from research_agent import progress
from video_agent.agent import DEFAULT_VIDEOS_PER_RUN, MAX_AGE_DAYS, MAX_VIDEOS_PER_RUN, video_item
from video_agent.caption import split_text

TOOL = "run_video_agent"
TIME = "about a minute"
# "Run the Video Agent…" at the start of the person's message: they asked for exactly this.
ASKED_RE = re.compile(r"^\s*(?:please\s+)?(?:run|start)\s+(?:the\s+)?video\s+agent\b", re.IGNORECASE)
ASK_FIRST = "Asking which videos to find"  # the row of a call that only came back with a question


def _router():
    from app.routers import videos  # here, as the app imports the agent package too

    return videos


def _n(count: int, one: str, many: str | None = None) -> str:
    return f"{count} {one if count == 1 else many or one + 's'}"


@dataclass
class _Plan:
    industry: str
    count: int
    sources: int


def _plan(a: dict[str, Any]) -> _Plan | ToolOutcome:
    """What to run, or what the person must be asked first (nothing is run then)."""
    asked = " ".join(str(a.get("industry") or "").split())
    with store.get_session() as s:
        channels: dict[int, int] = {}
        for (industry_id,) in s.query(Source.industry_id).filter(Source.source_type == "video"):
            channels[industry_id] = channels.get(industry_id, 0) + 1
        ready = [(i.name, channels[i.id]) for i in s.query(Industry.id, Industry.name).order_by(Industry.id)
                 if channels.get(i.id)]
    if not ready:
        return ToolOutcome.error(
            "The Video Agent was not run: there are no YouTube sources yet, and it finds videos in them. Tell the "
            "person to add YouTube channels on the Sources page."
        )
    found = next((r for r in ready if r[0].lower() == asked.lower()), None) if asked else None
    if asked and found is None:
        return ToolOutcome.error(
            f"The Video Agent was not run: “{asked}” has no YouTube sources, and it finds videos in them. It can run "
            f"for: {', '.join(name for name, _ in ready)}. Tell the person, and that YouTube channels are added on the "
            "Sources page."
        )
    questions = []
    if found is None:
        options = [f"“{name}” ({_n(n, 'YouTube source')})" for name, n in ready[:4]]
        if len(ready) == 1:
            options.append("“Another industry” (it needs its YouTube channels added on the Sources page first)")
        questions.append("Which industry should I find videos for? Options: " + ", ".join(options) + ".")
    count = a.get("video_count")
    if count is None:
        questions.append(
            f"How many new videos? Options: “{DEFAULT_VIDEOS_PER_RUN}” (recommended), “5”, “{MAX_VIDEOS_PER_RUN}”; they "
            f"can type any number from 1 to {MAX_VIDEOS_PER_RUN}."
        )
    if questions:
        return ToolOutcome.text(
            "Not run yet. Ask the person this with ask_user, all in ONE call, with these options:\n"
            + "\n".join(f"{n}. {q}" for n, q in enumerate(questions, 1))
            + f"\nThen call {TOOL} again with everything they said: industry and video_count.",
            summary=ASK_FIRST,
        )
    return _Plan(found[0], count, found[1])


def _preview(ctx: ToolContext, a: dict[str, Any]) -> ConfirmPreview | ToolOutcome | None:
    plan = _plan(a)
    if isinstance(plan, ToolOutcome):
        return plan
    if asked_directly(ctx, TOOL, ASKED_RE, (ASK_FIRST,)):
        return None
    return ConfirmPreview(
        title="Run the Video Agent?",
        lines=[
            f"Finds up to {_n(plan.count, 'new video')} for {plan.industry}",
            f"Reads {_n(plan.sources, 'YouTube source')}: uploads of the last {MAX_AGE_DAYS} days, 3 minutes or shorter",
            "The videos show here and are kept on the Video Agent page for everyone",
            f"Takes {TIME}. You can leave this page meanwhile.",
        ],
    )


# ---------------------------------------------------------------------------
# the result: a card for the person, short lines for the model


def _facts(v: dict[str, Any]) -> dict[str, Any]:
    return {k: v.get(k) for k in ("id", "title", "channel", "url", "duration_seconds", "published_at")}


def videos_card(made: str, videos: list[dict[str, Any]], *, industry: str | None = None,
                left_out: list[dict[str, Any]] | None = None, notes: list[str] | None = None) -> dict[str, Any]:
    """The chat's card with some kept videos. `made`: "found" (by this run) or "saved" (now downloading). Where each
    video is now (saving, saved, posted) the page reads itself, so a card from last week is never out of date."""
    return {
        "kind": "videos",
        "made": made,
        "industry": industry,
        "videos": [_facts(v) for v in videos],
        "left_out": left_out or [],
        "notes": notes or [],
    }


def _line(v: dict[str, Any]) -> str:
    seconds = v.get("duration_seconds")
    length = f"{seconds // 60}:{seconds % 60:02d}" if seconds else "length unknown"
    return f"- [video {v['id']}] {v['title']} ({v['channel']}, {length}, uploaded {(v.get('published_at') or '?')[:10]})"


def _notes(result: dict[str, Any]) -> list[str]:
    skipped = [f"Couldn't read {s.get('category') or s.get('url')}: {s.get('reason')}"
               for s in result.get("skipped_sources") or []]
    return skipped + list(result.get("warnings") or [])


@register(
    TOOL,
    "Run the Video Agent, as the Video Agent page does: it reads the YouTube sources, looks at uploads of the last "
    f"{MAX_AGE_DAYS} days, and keeps new videos of 3 minutes or shorter in which Microsoft shows a product in Dynatech's "
    "scope. The person watches the steps live and gets the videos as a card in the chat. Call it when the person asks "
    f"for new videos or to run the Video Agent; it takes {TIME}. Call it straight away with only what they said: it "
    "tells you what to ask them first (the industry and how many videos). Never fill these in yourself. To look at "
    "videos that were already kept, use list_videos instead.",
    obj(
        {
            "industry": {"type": "string", "description": "Only what the person said or answered; never your own guess"},
            "video_count": {
                "type": "integer", "minimum": 1, "maximum": MAX_VIDEOS_PER_RUN,
                "description": "How many videos. Only what the person said or answered; never your own guess",
            },
        },
        [],
    ),
    label=lambda a: "Running the Video Agent",
    confirm=_preview,
)
def t_run_video_agent(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    plan = _plan(a)
    if isinstance(plan, ToolOutcome):
        return plan

    def on_step(name: str, text: str) -> None:
        if ctx.run is not None and ctx.run.cancelled:
            raise progress.RunStopped()
        ctx.step(name, text)

    with progress.listen(on_step, ctx.step_note):
        result = _router().run_agent(industry=plan.industry, count=plan.count, current_user=current_user(ctx))

    status, videos, left_out = result["status"], result["videos"], result["left_out"]
    if status == "in_progress":
        return ToolOutcome.error(
            f"Not run: someone else is running the Video Agent for {plan.industry} right now. Tell the person to try "
            "again in a minute; the videos it keeps will be on the Video Agent page."
        )
    if status == "failed":
        return ToolOutcome.error(f"The Video Agent couldn't finish: {result['message']} Tell the person why in plain words.")

    notes = _notes(result)
    cards = [videos_card("found", videos, industry=result["industry"], left_out=left_out, notes=notes)] \
        if videos or left_out else []
    noted = "".join(f"\nNote: {n}" for n in notes)
    if status == "stopped":
        kept = "\n" + "\n".join(map(_line, videos)) if videos else ""
        return ToolOutcome(
            content=[{"type": "text", "text": f"The person stopped the Video Agent. {result['message']}{kept}"}],
            is_error=True, cards=cards,
            summary=f"Stopped: {_n(len(videos), 'video')} saved" if videos else "Stopped: nothing was saved",
        )
    reasons = "".join(f"\n- {v['title']}: {v['reason']}" for v in left_out[:10])
    left = f"\n\nLeft out ({len(left_out)}):{reasons}" if left_out else ""
    if not videos:
        return ToolOutcome.text(
            f"The Video Agent finished without a new video: {result['message']}{left}{noted}\n\nTell the person why in one "
            "or two plain sentences." + (" They see the ones left out, with the reasons, in a card." if left_out else ""),
            summary="No new videos",
            cards=cards,
        )
    fewer = f" They asked for {plan.count}; no other new video fitted." if len(videos) < plan.count else ""
    return ToolOutcome.text(
        f"The Video Agent finished: {_n(len(videos), 'new video')} kept for {result['industry']}.{fewer}\n"
        + "\n".join(map(_line, videos)) + left + noted
        + "\n\nThe person sees the videos in a card in the chat, each with a Save button, so don't list them again. "
        "Reply in two or three short sentences: anything they should know (fewer videos than asked, a source that "
        "couldn't be read), which one you would post first and why, and that Save downloads it for posting.",
        summary=f"Found {_n(len(videos), 'video')}",
        cards=cards,
    )


# ---------------------------------------------------------------------------
# saving


@register(
    "save_videos",
    "Save kept videos for posting, as the Save button does: each is downloaded from YouTube in the background, and the "
    "person can then preview it and write its caption. Only when the person asks to save them ('save the first one'). "
    "Needs video ids, from the Video Agent's result or list_videos. It posts nothing.",
    obj(
        {"video_ids": {"type": "array", "minItems": 1, "maxItems": MAX_VIDEOS_PER_RUN, "items": {"type": "integer"}}},
        ["video_ids"],
    ),
    label=lambda a: "Saving the video" if len(a.get("video_ids") or []) == 1 else "Saving the videos",
)
def t_save_videos(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    ids = list(dict.fromkeys(a["video_ids"]))
    with store.get_session() as s:
        there = {i for (i,) in s.query(Video.id).filter(Video.id.in_(ids))}
    missing = [i for i in ids if i not in there]
    if missing:
        return ToolOutcome.error(
            f"Nothing was saved: there is no video {', '.join(map(str, missing))}. Use list_videos to find the ids."
        )
    items, lines = [], []
    for video_id in ids:
        try:
            item = _router().save_video(video_id, current_user(ctx))
        except HTTPException as e:  # deleted a moment ago
            lines.append(f"- [video {video_id}] not saved: {e.detail}")
            continue
        items.append(item)
        state = "was already saved" if item["saved"]["status"] == "ready" else "downloading now"
        lines.append(f"- [video {video_id}] {item['title']}: {state}")
    if not items:
        return ToolOutcome.error("Nothing was saved.\n" + "\n".join(lines))
    started = sum(1 for item in items if item["saved"]["status"] != "ready")
    return ToolOutcome.text(
        "\n".join(lines)
        + "\n\nThe person follows the download in a card in the chat, and presses Preview there when it is done to watch "
        "it, write its LinkedIn caption and send it for approval. Say so in one short sentence.",
        summary=f"Saving {_n(started, 'video')}" if started else "Already saved",
        cards=[videos_card("saved", items)],
    )


# ---------------------------------------------------------------------------
# the caption


def _saved_id(ctx: ToolContext, video_id: int) -> tuple[dict[str, Any], int, bool]:
    """The video, its saved copy's id, and whether saving it was started now (a caption belongs to a saved video)."""
    with store.get_session() as s:
        row = s.get(Video, video_id)
        if row is None:
            raise HTTPException(404, f"There is no video {video_id}. Use list_videos to find its id.")
        saved = s.query(SavedVideo).filter_by(video_id=video_id).one_or_none()
        if saved is not None:
            return video_item(row), saved.id, False
    item = _router().save_video(video_id, current_user(ctx))
    return item, item["saved"]["id"], True


@register(
    "write_video_caption",
    "Write the LinkedIn caption of a kept video, or change it, from what is said in the video (its stored transcript). "
    "Put what the person wants in `request`, in their own words ('focus on cost savings', 'make the first line "
    "shorter', 'friendlier, with two hashtags'): a video that has a caption gets that change and the rest stays word "
    "for word; one without gets a new caption that does it. Without a request it writes the usual caption, or shows the "
    "one there is. The caption is always written: what the person gives that the video doesn't say (an event, a link, "
    "an offer) goes in and is highlighted as not from the video, and what nobody gave is left out and said. "
    "It is the same caption as in the video's Preview. A video that isn't saved yet is saved too. It "
    "sends nothing for approval. Needs the video's id, from the Video Agent's result or list_videos.",
    obj(
        {
            "video_id": {"type": "integer"},
            "request": {
                "type": "string",
                "description": "What the person wants, in their words. Never add your own facts or wishes",
            },
            "start_over": {
                "type": "boolean",
                "description": "true only when they want a completely new caption instead of a change to this one",
            },
            "undo": {"type": "boolean", "description": "true to put back the caption as it was before the last change"},
        },
        ["video_id"],
    ),
    label=lambda a: "Putting the caption back" if a.get("undo") else "Writing the video's caption",
)
def t_write_video_caption(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    from agent.tools.posts import caption_change

    request = " ".join(str(a.get("request") or "").split())[:1000] or None
    router, user = _router(), current_user(ctx)
    try:
        video, saved_id, saving = _saved_id(ctx, a["video_id"])
        _, _, before = router._draft_caption(saved_id)  # refuses a caption in review, approved or posted
        if a.get("undo"):
            with store.get_session() as s:
                newest = video_captions.latest_in(s, a["video_id"])
            # Only a change to the caption shown now: one sent and sent back starts again from what was sent.
            if not newest or newest["text"] != before or not newest["previous"]:
                return ToolOutcome.error("There is no earlier caption to go back to.")
            written = router.save_video_caption(saved_id, router.SaveCaptionRequest(text=newest["previous"]), user)
        else:
            with writing.listen(ctx.step, ctx.step_note):
                written = router.saved_video_caption(
                    saved_id, rewrite=bool(a.get("start_over")), payload=router.WriteCaptionRequest(request=request),
                    current_user=user,
                )
    except HTTPException as e:
        return ToolOutcome.error(f"{e.detail} Tell the person in plain words.")

    text, could_not = written["text"], written["could_not"] if request else None
    changed = before is not None and text != before
    made = "written" if before is None else "changed" if changed else "same"
    card = {"kind": "caption", "made": made, "video": _facts(video), "text": text}
    if changed:
        parts = [dict(zip(("caption", "hashtags"), split_text(t))) for t in (before, text)]
        if change := caption_change(*parts):
            card["change"] = change
    marks = written["not_in_video"]
    if marks:
        card["not_in_video"] = marks
    if could_not:
        card["could_not"] = could_not
    head = {
        "written": "Wrote the caption", "changed": "Changed the caption",
        "same": "Nothing changed: the caption is as it was" if request or a.get("undo") else "It already has this caption",
    }[made]
    notes = []
    if marks:
        notes.append("Not from the video, highlighted in the card: "
                     + " ".join(f"“{m['text']}” ({m['why']})" for m in marks)
                     + " Tell the person which words these are and to check them before posting.")
    if could_not:
        notes.append(f"Left out of what they asked: {could_not} Tell the person this.")
    if request and written["differs"] and made != "same":
        notes.append("As they asked, it differs from Marketing's usual shape for video captions ("
                     + "; ".join(written["differs"]) + "). Mention it only if a reviewer may object.")
    if written["from"] in (video_captions.NO_TRANSCRIPT, video_captions.TRANSCRIPT_UNREADABLE):
        notes.append(f"{written['note']} Tell the person.")
    if saving:
        notes.append("The video wasn't saved yet: it is downloading now, which the person sees in the card.")
    return ToolOutcome.text(
        f"{head} of video {video['id']} ({video['title']}):\n{text}\n" + "".join(f"\nNote: {n}" for n in notes)
        + "\n\nThe person sees the caption in a card in the chat, so don't repeat it. Reply in one or two short "
        "sentences: what it focuses on or what changed. They can ask for another change here, or press Preview in the "
        "card to edit it by hand and send it for approval.",
        summary={"written": "Caption written", "changed": "Caption changed", "same": "Caption not changed"}[made]
        if request or a.get("undo") or made != "same" else "Showing the caption",
        cards=[card],
    )
