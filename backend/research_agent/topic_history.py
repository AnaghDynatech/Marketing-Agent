"""Topics already made (Research Agent; the user's rule of 14 Dec 2026): the same topic is never made twice.

The model that writes the topics also gets the topics already made for the industry, as a numbered <history> list. For
every topic it writes, it names the history topic that already covers the same announcement, if any (`repeat_of`).
The code leaves those topics out and lists them on the run (`repeats`).

Which topics count (Marketing's rule of 17 Dec 2026): the topics made for the industry in the last
`topic_history_days` days (default 15, counted back in whole IST days from the day of the run, like the article age
limit), the newest `topic_history_max` of them (default 30). Topics from every run and refresh count (also those of the
earlier, removed version of the Research Agent), and so do topics added by hand. A topic whose post was deleted or
rejected still counts, because its news was covered. Topics of other industries do not count. In the web search step,
the topics this run has already chosen from the blogs join the list on top of that limit, so the web search can't
bring the same announcement back.

Each topic is one line: an id (H1, H2, ...); the day its news came out; its pillar; its name; its summary (the topic's
short brief); and its articles' titles. The news date is the earliest article's publish date stored with the topic,
else the fetch log's date for its main article. When neither is known, the line shows "made" and the day the topic was
made. A topic made twice (same name or same main link) is listed once, newest first.

A later, different announcement about the same product or feature is a new topic (for example: in preview, then
generally available). A topic marked as a repeat gets a second check before it is left out (repeat_check.py).
"""
from __future__ import annotations

from datetime import date, datetime

from . import dates

MAX_HISTORY_TOPICS = 30  # earlier topics sent to the model at most, newest first (config.topic_history_max)
MAX_TITLES = 3  # article titles per topic, main article first
MAX_TITLE_CHARS = 160
MAX_BRIEF_CHARS = 320  # a topic's summary (short brief, about 40 words)
_NO_ID = {"", "NONE", "NULL", "N/A"}

RULES = """Topics already made (rule: never make the same topic twice):
- <history> lists the newest topics already made for this industry in the last {days} days, newest first: by earlier \
runs, added by hand, or chosen earlier in this run ("this run"). Each line has an id (H1, H2, ...), the day its news \
came out ("news"; when that is unknown, "made" and the day the topic was made), its pillar when known, its name, its \
summary, and its articles' titles. They are not items to choose from.
- Never make a topic about an announcement a <history> topic already covers, even when the items are different, newer \
or recap articles about it. Leave those items out.
- A later, different announcement about the same product or feature is a new topic (for example: it was in preview \
and is now generally available; a new price or licence; an end of support; a new capability).
- A topic is a repeat only when it reports the SAME announcement as a <history> topic: the same product and the same \
news. A different product is never a repeat (for example "What's new in Dynamics 365 Field Service" is not a repeat \
of "What's new in Dynamics 365 Commerce"), and neither is a different feature or release of the same product (for \
example a new catalog feature in OneLake is not a repeat of an overview of OneLake).
- history_note: one short sentence on what is new compared to the closest <history> topic, naming its id (for \
example: 'H3 covered the preview; this is general availability.'), or 'Nothing similar in the history.'
- repeat_of: the id of the <history> topic that already covers this topic's announcement, else null. When your \
history_note says what is new, repeat_of is null. A topic with a repeat_of is left out, so make a different topic \
instead when the items allow it."""


def rules_text(days: int) -> str:
    return RULES.format(days=days)


def _text(value: object, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _day(value: object) -> date | None:
    """A stored date ('2026-12-03', a date or a datetime) as a day; None when it isn't one."""
    if isinstance(value, datetime):
        return dates.ist_day(value)
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


# ------------------------------------------------------------------------------------------------- the entries

def saved_entry(topic_name: str, short_brief: str | None, made_at: datetime | None, source_link: str | None,
                own_topic: bool, details: dict | None = None,
                logged: tuple[str | None, datetime | None] | None = None) -> dict:
    """A saved topic as a history entry. `details`: what was stored with it when it was created (its sources and
    pillar; cache.stored_topic_details). `logged`: the fetch log's (title, publish date) of its main link, for
    topics saved before their sources were stored."""
    details = details or {}
    sources = [s for s in details.get("sources") or [] if isinstance(s, dict)]
    days = [d for d in (_day(s.get("published")) for s in sources) if d]
    # Topics typed by hand store their link as the title when the link was never fetched: that is not a title.
    titles = [_text(s["title"], MAX_TITLE_CHARS) for s in sources if s.get("title") and s.get("title") != s.get("url")]
    logged_title, logged_published = logged or (None, None)
    news = min(days) if days else _day(logged_published)
    if not titles and logged_title:
        titles = [_text(logged_title, MAX_TITLE_CHARS)]
    return {
        "topic_name": _text(topic_name, 300), "short_brief": _text(short_brief, MAX_BRIEF_CHARS),
        "made_on": _day(made_at), "news_date": news, "pillar": details.get("pillar"),
        "titles": titles[:MAX_TITLES], "source_link": source_link or "",
        "own_topic": bool(own_topic), "this_run": False,
    }


def run_entry(topic: dict, today: date) -> dict:
    """A topic this run has already chosen from the blog sources, for the web search step's list."""
    return {
        "topic_name": _text(topic["topic_name"], 300), "short_brief": _text(topic.get("short_brief"), MAX_BRIEF_CHARS),
        "made_on": today, "news_date": topic.get("_first_published"), "pillar": topic.get("pillar"),
        "titles": [_text(s["title"], MAX_TITLE_CHARS) for s in topic.get("sources") or [] if s.get("title")][:MAX_TITLES],
        "source_link": topic.get("source_link") or "", "own_topic": False, "this_run": True,
    }


def numbered(entries: list[dict], limit: int | None = None) -> list[dict]:
    """The entries as the model sees them, in the order given (newest first): a topic made twice (same name, or same
    main link) only once, each with its id (H1, H2, ...). At most `limit` earlier topics (default MAX_HISTORY_TOPICS);
    the topics chosen earlier in this run ("this run") are always kept and don't count towards it."""
    limit = MAX_HISTORY_TOPICS if limit is None else limit
    names: set[str] = set()
    links: set[str] = set()
    kept = []
    earlier = 0
    for e in entries:
        name, link = e["topic_name"].casefold(), e.get("source_link") or ""
        if name in names or (link and link in links):
            continue
        if not e.get("this_run"):
            if earlier >= limit:
                continue
            earlier += 1
        names.add(name)
        if link:
            links.add(link)
        kept.append(e)
    return [{**e, "id": f"H{i}"} for i, e in enumerate(kept, 1)]


# ---------------------------------------------------------------------------------------------- for the model

def when(entry: dict) -> str:
    """'news from 2026-12-03, made on 2026-12-05', for people (the left-out list and the log)."""
    if entry.get("this_run"):
        return "made in this run"
    parts = []
    if entry.get("news_date"):
        parts.append(f"news from {entry['news_date'].isoformat()}")
    if entry.get("made_on"):
        parts.append(f"made on {entry['made_on'].isoformat()}")
    return ", ".join(parts) or "date unknown"


def line(entry: dict) -> str:
    """'H1 | news 2026-12-03 | Data & BI | Topic name | summary: Its brief. | articles: "Title"; "Title"'."""
    news, made = entry.get("news_date"), entry.get("made_on")
    parts = [entry["id"], f"news {news.isoformat()}" if news else f"made {made.isoformat()}" if made else "date unknown"]
    if entry.get("this_run"):
        parts.append("this run")
    elif entry.get("own_topic"):
        parts.append("added by hand")
    if entry.get("pillar"):
        parts.append(entry["pillar"])
    parts.append(entry["topic_name"])
    if entry.get("short_brief"):
        parts.append(f"summary: {entry['short_brief']}")
    if entry.get("titles"):
        parts.append("articles: " + "; ".join(f'"{t}"' for t in entry["titles"]))
    return " | ".join(parts)


def history_block(entries: list[dict], days: int) -> str:
    """The numbered entries for the model's input."""
    lines = [f"<history> Topics already made for this industry in the last {days} days, newest first. They are not "
             "items to choose from; never make one of them again."]
    lines += [line(e) for e in entries] or ["(none)"]
    lines.append("</history>")
    return "\n".join(lines)


def clean_id(value: object) -> str | None:
    """The model's repeat_of as an id ('H3'); None for null, empty or 'none'."""
    text = str(value).strip().upper() if value is not None else ""
    return None if text in _NO_ID else text


# ---------------------------------------------------------------------------------------- after the model

def split_repeats(topics: list[dict], entries: list[dict]) -> tuple[list[dict], list[dict]]:
    """(the topics that are new; the topics left out as repeats, each {title, url, reason}). A topic is a repeat when
    the model named the history topic that covers the same announcement (`_repeat_of`)."""
    by_id = {e["id"]: e for e in entries}
    kept, repeats = [], []
    for t in topics:
        entry = by_id.get(t.get("_repeat_of") or "")
        if entry is None:
            kept.append(t)
            continue
        note = t.get("_history_note")
        repeats.append({"title": t["topic_name"], "url": t["source_link"],
                        "reason": f"Same announcement as '{entry['topic_name']}' ({when(entry)})."
                                  + (f" {note}" if note else "")})
    return kept, repeats
