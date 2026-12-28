"""Pending requests in the chat: what waits for the person's review, by their role, and what they sent themselves
(app/pending_reviews.py). It comes back as a card (`kind: "reviews"`) with a preview of each post and video. The card
keeps what was waiting when it was made; the page reads what is still waiting when it shows it. Nothing here approves
or sends back: the person does that with the buttons in the preview, or on the approvals pages.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from agent import store
from agent.outcome import ToolOutcome
from agent.tools.registry import ToolContext, obj, register
from app.pending_reviews import POST, VIDEO, pending_for
from app.workflow import IST, stages_for_role

CARD_LIMIT = 50  # rows in one card
CAPTION_CHARS = 220
STAGE_NAMES = {"marketing": "Marketing", "director": "the Director"}


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= CAPTION_CHARS else text[:CAPTION_CHARS].rstrip() + "…"


def _line(i: dict[str, Any]) -> str:
    what = f"post {i['post_id']} version {i['version_number']}" if i["kind"] == POST else f"video {i['video_id']}"
    sent = f" on {datetime.fromisoformat(i['requested_at']).astimezone(IST):%d %b %Y}" if i["requested_at"] else ""
    return f"- [{what}] {i['title']} · waits for {STAGE_NAMES[i['stage']]} · sent by {i['requested_by']}{sent}"


@register(
    "list_pending_requests",
    "Show the approval requests that are waiting now, posts and videos, as this person's role sees them: a Marketing "
    "Head gets what waits for Marketing, a Director what waits for the Director, an Admin both, and everyone the ones "
    "they sent themselves. The person sees them in a card with a preview of each. Use it for 'pending requests', 'what "
    "is waiting for my approval', 'what did I send that is still in review'. Leave `only` out unless they ask for only "
    "posts or only videos.",
    obj({"only": {"type": "string", "enum": ["posts", "videos"]}}, []),
    label=lambda a: "Looking up pending requests",
)
def t_list_pending_requests(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    with store.get_session() as s:
        items = pending_for(s, ctx.user_id, ctx.user_role)
    only = a.get("only")
    if only:
        items = [i for i in items if i["kind"] == (POST if only == "posts" else VIDEO)]
    what = only or "posts or videos"
    reviewer = bool(stages_for_role(ctx.user_role))
    if not items:
        why = (f"No {what} wait for this person's review, and none they sent are waiting." if reviewer else
               f"None of the {what} this person sent are waiting for approval. Their role reviews nothing itself, so "
               "other people's requests aren't in here; search_posts by status finds those if they ask for them.")
        return ToolOutcome.text(why, summary="Nothing is waiting")
    mine = [i for i in items if i["for_me"]]
    sent = [i for i in items if not i["for_me"]]
    parts = []
    if mine:
        parts.append(f"Waiting for this person's review ({len(mine)}):\n" + "\n".join(map(_line, mine[:CARD_LIMIT])))
    if sent:
        parts.append(f"Sent by this person, waiting for someone else ({len(sent)}):\n"
                     + "\n".join(map(_line, sent[:CARD_LIMIT])))
    shown = [*mine, *sent][:CARD_LIMIT]
    if len(shown) < len(items):
        parts.append(f"The card shows {len(shown)} of the {len(items)}; the rest are on the Approvals pages.")
    parts.append(
        "The person sees these in a card, each with a preview icon, so don't list them again: say in one or two short "
        "sentences how many wait and which has waited longest."
        + (" You can't approve or send back yourself: they do it with Approve and Request changes in the preview." if mine else "")
    )
    return ToolOutcome.text(
        "\n\n".join(parts),
        summary=f"{len(items)} pending request{'' if len(items) == 1 else 's'}",
        cards=[{
            "kind": "reviews",
            "reviewer": reviewer,
            "total": len(items),
            "items": [{**i, "caption": _short(i["caption"])} for i in shown],
        }],
    )
