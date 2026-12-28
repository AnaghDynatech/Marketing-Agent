"""Running the Research Agent from the chat: the Assistant starts it, each step shows live, and the topics it finds
come back as a card in the chat.

The run is the Research Agent page's own (app/routers/research.py trigger_research), as the person whose chat this
is, so the same rules, records and saved topics apply. It takes a few minutes, in the reply's own background thread.

Who says go: the page's "/" menu (Agents > Research Agent) writes "Run the Research Agent…", and a message that asks
for the run in those words starts it at once. When the Assistant proposes a run itself, the person gets the
"Go ahead?" card first. Before a run the person is always asked for what they didn't say (the user's wish, 28 Dec 2026):
the industry, how many topics, and, when today's research is already there, whether to show it or research again. The
tool names the questions and their options; the model asks them all in one ask_user card.

In that card a person selects the topics they like (app/topic_picks.py; private to them, the same in all their chats).
list_selected_topics shows only those, and select_topics changes them when they say so in words. show_topics gives the
same card with every topic in the app.
"""
from __future__ import annotations

import dataclasses
import re
from datetime import date, timezone
from typing import Any

from agent import store
from agent.acting import current_user
from agent.outcome import ToolOutcome
from agent.tools.direct import asked_directly
from agent.tools.read import _matches, _since, _words
from agent.tools.registry import ConfirmPreview, ToolContext, obj, register
from app import topic_picks
from app.db.models import Industry, Post, ResearchRun, Source, Topic
from research_agent import cache, progress
from research_agent.config import MAX_TOPICS_PER_RUN, MIN_TOPICS_PER_RUN, load_config

TOOL = "run_research"
SHOW, AGAIN = "show", "again"
TIME = "4 to 7 minutes"
# "Run the Research Agent…" at the start of the person's message: they asked for exactly this.
ASKED_RE = re.compile(r"^\s*(?:please\s+)?(?:run|start)\s+(?:the\s+)?research\s+agent\b", re.IGNORECASE)
# Activity rows of calls that only came back with a question for the person: no run was made.
ASK_FIRST = "Asking what to research"
ASKED = (ASK_FIRST, "Asking which industry", "Today's research is already there")  # the last two: chats before 28 Dec
STOPPED = "Stopped: nothing was saved"


def _router():
    from app.routers import research  # here, as the app imports the agent package too

    return research


@dataclasses.dataclass
class _Plan:
    industry: str
    count: int
    choice: str | None  # SHOW, AGAIN, or None when there is no run today
    blogs: int


def _todays_run(session, industry_id: int) -> tuple[int, Any] | None:
    """(topics, when it was made) of today's latest good research for this industry, or None."""
    run = (
        session.query(ResearchRun)
        .filter(ResearchRun.industry_id == industry_id, ResearchRun.ist_date == date.fromisoformat(cache.ist_today()))
        .order_by(ResearchRun.started_at.desc(), ResearchRun.id.desc())
        .first()
    )
    if run is None or run.status not in ("ok", "partial") or not cache.is_marked(run.warnings):
        return None
    topics = session.query(Topic.id).filter(Topic.research_run_id == run.id).count()
    return (topics, run.finished_at or run.started_at) if topics else None


def _plan(a: dict[str, Any]) -> _Plan | ToolOutcome:
    """What to run, or what the person must be asked first (nothing is run then)."""
    from agent.tools.read import _when

    asked = " ".join(str(a.get("industry") or "").split())
    with store.get_session() as s:
        industries = s.query(Industry.id, Industry.name).order_by(Industry.id).all()
        blogs: dict[int, int] = {}
        for (industry_id,) in s.query(Source.industry_id).filter(Source.source_type == "blog"):
            blogs[industry_id] = blogs.get(industry_id, 0) + 1
        ready = [i for i in industries if blogs.get(i.id)]
        if not ready:
            return ToolOutcome.error(
                "No research was run: there are no blog sources yet, and topics are made from them. Tell the person "
                "to add blogs on the Sources page."
            )
        names = ", ".join(i.name for i in ready)
        choice, count = a.get("if_run_today"), a.get("topic_count")
        found = next((i for i in ready if i.name.lower() == asked.lower()), None) if asked else None
        if asked and found is None:
            return ToolOutcome.error(
                f"No research was run: “{asked}” has no blog sources, and topics are made from them. Research can run "
                f"for: {names}. Tell the person, and that blogs are added on the Sources page."
            )
        if found is None and choice == SHOW and len(ready) == 1:
            found = ready[0]  # today's topics can only be this industry's
        today = {i.name: run for i in ([found] if found else ready) if (run := _todays_run(s, i.id)) is not None}
        questions = []
        if found is None:
            options = [f"“{i.name}” ({blogs[i.id]} blog source{'s' if blogs[i.id] != 1 else ''})" for i in ready[:4]]
            if len(ready) == 1:
                options.append("“Another industry” (it needs its blogs added on the Sources page first)")
            questions.append("Which industry should I research? Options: " + ", ".join(options) + ".")
        if choice is None and today:
            there = "; ".join(f"{name}: {topics} topic{'s' if topics != 1 else ''}, made {_when(made)}"
                              for name, (topics, made) in today.items())
            questions.append(
                f"Today's research is already there ({there}). Show it or research again? Options: “Show today's "
                f"topics” (recommended, at once), “Research again” (takes {TIME}, and finds only topics not made "
                "before)."
            )
        if count is None and choice != SHOW:
            questions.append(
                f"How many new topics{', if I research again' if choice is None and today else ''}? Options: "
                f"“{MAX_TOPICS_PER_RUN}” (recommended), “5”, “3”; they can type any number from {MIN_TOPICS_PER_RUN} "
                f"to {MAX_TOPICS_PER_RUN}."
            )
        if questions:
            return ToolOutcome.text(
                "Not run yet. Ask the person this with ask_user, all in ONE call, with these options:\n"
                + "\n".join(f"{n}. {q}" for n, q in enumerate(questions, 1))
                + "\nThen call run_research again with everything they said: industry, topic_count, and if_run_today "
                f"(“{SHOW}” or “{AGAIN}”) when today's research was asked about.",
                summary=ASK_FIRST,
            )
        return _Plan(found.name, count or MAX_TOPICS_PER_RUN, choice, blogs[found.id])


def _preview(ctx: ToolContext, a: dict[str, Any]) -> ConfirmPreview | ToolOutcome | None:
    plan = _plan(a)
    if isinstance(plan, ToolOutcome):
        return plan
    if plan.choice == SHOW or asked_directly(ctx, TOOL, ASKED_RE, ASKED):
        return None
    return ConfirmPreview(
        title="Run the Research Agent?",
        lines=[
            f"Finds up to {plan.count} new topic{'s' if plan.count != 1 else ''} for {plan.industry}",
            f"Reads {plan.blogs} blog source{'s' if plan.blogs != 1 else ''}, and searches the web when they give too few",
            "The topics show here and are saved on the Topics page for everyone",
            f"Takes {TIME}. You can leave this page meanwhile.",
        ],
        warnings=["Today's research is already there; this makes another run."] if plan.choice == AGAIN else [],
    )


# ---------------------------------------------------------------------------
# the result: a card for the person, short lines for the model


def _main_source(t: dict[str, Any]) -> dict[str, Any]:
    sources = t.get("sources") or []
    return next((x for x in sources if x.get("is_primary")), sources[0] if sources else {})


def topics_card(result: dict[str, Any], made: str, posts: dict[int, int]) -> dict[str, Any]:
    """The chat's card with every topic of a run. `made`: "new" (this run), "today" (today's saved run) or "earlier"
    (today's run failed; the last good one); "selected" is the person's own selection, from any run; "all" is every topic
    in the app and "matching" the ones they asked for, newest first, `total` of them. `posts`: topic id -> the newest post
    made from it."""
    return {
        "kind": "topics",
        "industry": result["industry"],
        "ist_date": result["ist_date"],
        "made": made,
        "asked": result.get("topics_per_run"),
        "notes": list(result.get("warnings") or []),
        "total": result.get("total") or len(result["topics"]),
        "topics": [
            {
                "topic_id": t.get("id"), "rank": t["rank"], "name": t["topic_name"], "brief": t["short_brief"],
                "score": t["score"], "pillar": t.get("pillar"), "by_hand": bool(t.get("by_hand")),
                "source_name": _main_source(t).get("source"), "source_link": t["source_link"],
                "sources": len(t.get("sources") or []) or 1, "from_web": t["source_type"] == "web_news",
                "review_reason": t.get("review_reason") if t.get("needs_review") else None,
                "post_id": posts.get(t.get("id")), "made_on": t.get("made_on"),
                # For the topic's popup, so it opens without asking the server.
                **({"caption": t.get("caption") or "", "source_list": t.get("sources") or [],
                    "citations": t.get("citations") or []} if n < POPUP_TEXT else {}),
            }
            for n, t in enumerate(result["topics"])
        ],
    }


def _posts_of(topic_ids: list[int]) -> dict[int, int]:
    if not topic_ids:
        return {}
    with store.get_session() as s:
        rows = s.query(Post.topic_id, Post.id).filter(Post.topic_id.in_(topic_ids)).order_by(Post.id)
        return {topic_id: post_id for topic_id, post_id in rows}


def _found(result: dict[str, Any], made: str) -> ToolOutcome:
    topics = result["topics"]
    card = topics_card(result, made, _posts_of([t["id"] for t in topics if t.get("id")]))
    n = len(topics)
    count = f"{n} topic{'s' if n != 1 else ''}"
    head = {
        "new": f"The Research Agent finished: {count} found for {result['industry']} and saved.",
        "today": f"Today's saved research for {result['industry']}: {count}. No new research was run.",
        "earlier": f"Today's research failed, so nothing new was made. These are the {count} of the last good run, "
                   f"{result['ist_date']}. Tell the person that first.",
    }[made]
    lines = []
    for t in card["topics"]:
        extra = [f"score {t['score']}"]
        if t["pillar"]:
            extra.append(t["pillar"])
        extra.append(f"{t['sources']} source{'s' if t['sources'] != 1 else ''}")
        if t["post_id"]:
            extra.append(f"already has post {t['post_id']}")
        if t["review_reason"]:
            extra.append(f"check first: {t['review_reason']}")
        lines.append(f"{t['rank']}. [topic {t['topic_id']}] {t['name']} — {t['brief']} ({'; '.join(extra)})")
    notes = "\n".join(f"Note: {w}" for w in card["notes"])
    return ToolOutcome.text(
        f"{head}\n\n" + "\n".join(lines) + (f"\n\n{notes}" if notes else "")
        + "\n\nThe person sees every topic in a card in the chat, each with a button to make a post from it, so don't "
        "list them again. Reply in two or three short sentences: anything they should know from the notes (fewer "
        "topics than asked, a topic to check first), and which one you would post first and why.",
        summary=f"Found {count}" if made == "new" else f"Showing {count}",
        cards=[card],
    )


@register(
    TOOL,
    "Run the Research Agent, as the Research Agent page does: it reads the blog sources, writes up to 10 new topics "
    "for LinkedIn posts, checks them against Dynatech's scope, adds more sources and saves them. The person watches "
    "the steps live and gets all the topics as a card in the chat. Call it when the person asks for new topics or to "
    f"run research; it takes {TIME}. Call it straight away with only what they said: it tells you what to ask them "
    "first (the industry, how many topics, and whether to show today's topics or research again). Never fill these in "
    "yourself. To look at topics that exist, use list_topics instead.",
    obj(
        {
            "industry": {"type": "string", "description": "Only what the person said or answered; never your own guess"},
            "topic_count": {
                "type": "integer", "minimum": MIN_TOPICS_PER_RUN, "maximum": MAX_TOPICS_PER_RUN,
                "description": "How many topics. Only what the person said or answered; never your own guess",
            },
            "if_run_today": {
                "type": "string", "enum": [SHOW, AGAIN],
                "description": "Only after the person chose: show today's saved topics, or research again",
            },
        },
        [],
    ),
    label=lambda a: "Opening today's research" if a.get("if_run_today") == SHOW else "Running the Research Agent",
    confirm=_preview,
)
def t_run_research(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    plan = _plan(a)
    if isinstance(plan, ToolOutcome):
        return plan
    if plan.choice == SHOW:
        saved = cache.load_cached_run(load_config(), plan.industry, cache.ist_today())
        if saved is None or not saved.topics:
            return ToolOutcome.error(
                f"There is no research for {plan.industry} today. Offer to run it (run_research without if_run_today)."
            )
        return _found(dataclasses.asdict(saved), "today")

    def on_step(name: str, text: str) -> None:
        if ctx.run is not None and ctx.run.cancelled:
            raise progress.ResearchStopped()
        ctx.step(name, text)

    try:
        with progress.listen(on_step):
            result = _router().trigger_research(
                industry=plan.industry, refresh=plan.choice == AGAIN, topics_per_run=plan.count,
                current_user=current_user(ctx),
            )
    except progress.ResearchStopped:
        return ToolOutcome(
            content=[{"type": "text", "text": "The person stopped the research before it finished: nothing was saved."}],
            is_error=True, summary=STOPPED,
        )
    if result["status"] == "in_progress":
        return ToolOutcome.error(
            f"Not run: someone else is researching {plan.industry} right now. Tell the person to try again in a few "
            "minutes; the topics will then be there as today's research."
        )
    why = " ".join(result.get("warnings") or []) or "no reason was given"
    if not result["topics"]:
        return ToolOutcome.error(f"The research found no topics: {why} Tell the person why in plain words.")
    if result["ist_date"] != cache.ist_today():
        return _found(result, "earlier")
    return _found(result, "today" if result.get("from_cache") else "new")


# ---------------------------------------------------------------------------
# topics from any run: the ones the person selected, and all of them

SELECTED_SHOWN = 50
ALL_SHOWN = 200
POPUP_TEXT = 30  # topics whose caption and sources are in the card; the popup reads the others' when it is opened


def _stored_topics(session, ids: list[int]) -> tuple[list[dict[str, Any]], str]:
    """(the topics as topics_card reads them, in the order of `ids`; the industries they are for)."""
    if not ids:
        return [], ""
    rows = {t.id: (t, name) for t, name in session.query(Topic, Industry.name).join(
        Industry, Topic.industry_id == Industry.id).filter(Topic.id.in_(ids))}
    details = cache.stored_topic_details(session, ids)
    topics = []
    for rank, topic_id in enumerate(ids, 1):
        t, _ = rows[topic_id]
        d = details.get(topic_id, {})
        needs_review, reason = cache._review(d)
        made = t.created_at if t.created_at.tzinfo else t.created_at.replace(tzinfo=timezone.utc)
        topics.append({
            "id": t.id, "rank": rank, "topic_name": t.topic_name, "caption": t.caption,
            "short_brief": t.short_brief, "score": t.score, "citations": d.get("citations") or [],
            "pillar": d.get("pillar"), "sources": d.get("sources") or [], "source_type": t.source_type,
            "source_link": t.source_link, "needs_review": needs_review, "review_reason": reason,
            "made_on": made.astimezone(cache.IST).date().isoformat(), "by_hand": bool(t.is_own_topic),
        })
    return topics, ", ".join(dict.fromkeys(name for _, name in rows.values()))


@register(
    "list_selected_topics",
    "Show the topics this person selected (the ones they like), from any research run, as a card in the chat. Use it "
    "for 'my selected topics', 'the topics I liked' or 'my shortlist', and before making posts from them.",
    obj({}, []),
    label=lambda a: "Opening the selected topics",
)
def t_list_selected_topics(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    with store.get_session() as s:
        ids = topic_picks.picked_ids(s, ctx.user_id)
        total, ids = len(ids), ids[:SELECTED_SHOWN]
        topics, industries = _stored_topics(s, ids)
    if not topics:
        return ToolOutcome.text(
            "The person has no selected topics. Tell them how: press Select beside a topic in the Research Agent's "
            "card, or name the topics to select here.",
            summary="No topics selected yet",
        )
    notes = [f"The latest {len(topics)} of {total} selected topics."] if total > len(topics) else []
    card = topics_card({"industry": industries, "ist_date": cache.ist_today(), "topics": topics, "warnings": notes},
                       "selected", _posts_of(ids))
    lines = [
        f"{t['rank']}. [topic {t['topic_id']}] {t['name']} — {t['brief']} (score {t['score']}; found {t['made_on']}"
        + (f"; already has post {t['post_id']}" if t["post_id"] else "") + ")"
        for t in card["topics"]
    ]
    return ToolOutcome.text(
        f"{total} selected topic{'s' if total != 1 else ''}, the latest selected first:\n" + "\n".join(lines)
        + "\n\nThe person sees them in a card in the chat, so don't list them again: reply in one or two short "
        "sentences.",
        summary=f"Showing {len(topics)} selected topic{'s' if len(topics) != 1 else ''}",
        cards=[card],
    )


@register(
    "show_topics",
    "Show the person the topics in the app as a card in the chat, newest first, each with a preview, Select and Make a "
    "post. Use it when they want to see topics: 'show all the topics' (give nothing: every topic, from any date), 'show "
    "the topics about Copilot' (query), 'show this week's topics' (days). To look something up for yourself use "
    "list_topics; for the ones they selected, list_selected_topics.",
    obj(
        {
            "query": {"type": "string", "description": "Words that must all appear, only when they named a subject"},
            "days": {"type": "integer", "minimum": 1, "maximum": 365, "description": "Only when they named a period"},
        },
        [],
    ),
    label=lambda a: f"Opening the topics about “{a['query']}”" if a.get("query") else "Opening the topics",
)
def t_show_topics(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    days, words = a.get("days"), _words(a.get("query"))
    about = (f" about “{a['query'].strip()}”" if words else "") + (f" from the last {days} days" if days else "")
    with store.get_session() as s:
        q = s.query(Topic.id, Topic.topic_name, Topic.short_brief, Topic.caption) if words else s.query(Topic.id)
        if days:
            q = q.filter(Topic.created_at >= _since(days))
        ids = [r.id for r in q.order_by(Topic.created_at.desc(), Topic.id.desc())
               if not words or _matches(" ".join([r.topic_name, r.short_brief or "", r.caption or ""]), words)]
        total, ids = len(ids), ids[:ALL_SHOWN]
        topics, industries = _stored_topics(s, ids)
    if not topics:
        return ToolOutcome.text(
            f"There are no topics{about}. " + ("Tell the person, and suggest other words or a longer period." if about else
                                               "The Research Agent finds them: offer to run it."),
            summary="No topics found",
        )
    notes = [f"Topics{about}."] if about else []
    if total > len(topics):
        notes.append(f"Showing the newest {len(topics)} of {total}. The Topics page has them all.")
    card = topics_card(
        {"industry": industries, "ist_date": cache.ist_today(), "topics": topics, "warnings": notes, "total": total},
        "matching" if about else "all", _posts_of(ids),
    )
    lines = [
        f"{t['rank']}. [topic {t['topic_id']}] {t['name']} ({'added by hand' if t['by_hand'] else f'score {t["score"]}'}; "
        f"{t['made_on']}" + (f"; already has post {t['post_id']}" if t["post_id"] else "") + ")"
        for t in card["topics"]
    ]
    return ToolOutcome.text(
        f"{total} topic{'s' if total != 1 else ''}{about}, newest first"
        + (f" (the newest {len(lines)} here)" if total > len(lines) else "") + ":\n" + "\n".join(lines)
        + "\n\nThe person sees them in a card in the chat, so don't list them again: say in one short sentence how many "
        "there are.",
        summary=f"Showing {len(topics)} topic{'s' if len(topics) != 1 else ''}",
        cards=[card],
    )


@register(
    "select_topics",
    "Select topics for this person (the ones they like), or take them off their selection, when they say so ('select "
    "1, 3 and 5', 'take topic 270 off'). Needs topic ids: numbers in a topics card are places in the list, so use the "
    "ids that card's result gave. It only changes their own selection; it makes no post.",
    obj(
        {
            "topic_ids": {"type": "array", "minItems": 1, "maxItems": 50, "items": {"type": "integer"}},
            "selected": {"type": "boolean", "description": "true to select them, false to take them off"},
        },
        ["topic_ids", "selected"],
    ),
    label=lambda a: "Taking topics off the selection" if a.get("selected") is False else "Selecting topics",
)
def t_select_topics(ctx: ToolContext, a: dict[str, Any]) -> ToolOutcome:
    ids, selected = list(dict.fromkeys(a["topic_ids"])), a["selected"]
    with store.get_session() as s:
        names = dict(s.query(Topic.id, Topic.topic_name).filter(Topic.id.in_(ids)).all())
        missing = [i for i in ids if i not in names]
        if missing:
            return ToolOutcome.error(f"Nothing changed: there is no topic {', '.join(map(str, missing))}.")
        changed = topic_picks.set_picked(s, ctx.user_id, ids, selected)
        total = len(topic_picks.picked_ids(s, ctx.user_id))
    ctx.emit("selection_updated")
    done = "Selected" if selected else "Taken off the selection"
    return ToolOutcome.text(
        f"{done}: " + "; ".join(f"[topic {i}] {names[i]}" for i in ids) + f". The person now has {total} selected.",
        summary=f"{done}: {len(changed)} topic{'s' if len(changed) != 1 else ''}",
    )
