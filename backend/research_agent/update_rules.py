"""Major and minor updates (improved Research Agent only; requirement from the user and the Marketing team).

Every topic is labelled by the model that writes it: a MAJOR update (customers can do something they could not do
before, or must act or plan) or a MINOR update (the same thing as before, better, faster, in more places or with more
options). The code then applies the time windows, counted back in whole days (IST) from the day of the run:

- a major update counts only if its first article was published in the last 7 days;
- a minor update counts if its first article was published in the last 14 days;
- anything older is left out (and reported), and major updates get a small score boost.

A topic's date is its EARLIEST article: that is when the news came out, so a later recap article never makes old news
look new. To tell new from already known, the model also sees the topics made in the last 15 days (`history_block`).
The rulebook and its examples (`rules_text`) are a first draft for the Marketing team to edit; the examples only use
products from Dynatech's pillars (scope_judge/scope.py) and are illustrations, not real announcements.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable

IST = timezone(timedelta(hours=5, minutes=30))

MAJOR = "major"
MINOR = "minor"
UPDATE_TYPES = (MAJOR, MINOR)
LABELS = {MAJOR: "Major update", MINOR: "Minor update"}

MAX_HISTORY_TOPICS = 150  # topic history lines sent to the model at most (newest first)
MAX_HISTORY_BRIEF_CHARS = 200


# ------------------------------------------------------------------------------------------------ the rulebook

RULES = """Update type (Marketing rules): label every topic as a "major" or a "minor" update.
- major: customers can now do something they could NOT do before, or they must act or plan (a new price or licence, \
an end of support, a feature becoming generally available).
- minor: the SAME thing as before, done better, faster, in more places or with more options.
- Decide from the topic's articles first (words like "introducing", "new agent", "now generally available" point to \
major; "adds support for", "improvements", "more connectors", monthly round-ups of small changes point to minor), \
then from what you know about the product.
- Use the <history> list (topics already made in the last {history_days} days): when it already covers the feature \
and the new articles only add a little to it, the topic is minor. When it covered something in preview and the \
feature is now generally available, the topic is major.
- update_reason: one short sentence that names the evidence (for example: 'The article says it is now generally \
available.').
- update_unsure: true when the articles are too thin to tell; still give your best label. Otherwise false.
- Label honestly. Never label a topic minor only so that it is kept.

Examples of major updates (illustrations of the pattern, not real news):
- Copilot Studio agents can now operate websites and desktop apps on their own. Major: a new kind of task.
- Microsoft Foundry adds a new family of reasoning models for building agents. Major: a capability customers did not \
have.
- Azure AI Search introduces agentic retrieval: it plans and runs several searches to answer one question. Major: a \
new way of searching, not a tweak.
- Microsoft Fabric adds SQL databases as a new workload inside Fabric. Major: a new product inside the platform.
- Copilot in Power BI is now generally available (it was in preview). Major: customers can use it in production now.
- Microsoft Purview can now find and protect sensitive data used by AI agents. Major: new protection for a new risk.
- Dynamics 365 Sales introduces an agent that researches and qualifies new leads on its own. Major: a new capability.
- Dynamics 365 Finance changes its licensing; current customers move to the new model at renewal. Major: customers \
must plan for it.
- Power Apps builds a working app with its data from a plain-language description. Major: a new way to build apps.
- Microsoft Sentinel moves to a new security data lake that keeps data longer at lower cost. Major: a platform change \
customers plan around.
- An older version of a Dynamics 365 Customer Service feature retires on a set date. Major: customers must act before \
a deadline.
- Azure Kubernetes Service (AKS) launches a new mode where clusters set themselves up and scale. Major: a new way to \
run the service.

Examples of minor updates (illustrations of the pattern, not real news):
- Power BI monthly round-up: three new formatting options and one new chart type. Minor: small additions.
- Data Factory adds 15 new connectors. Minor: more options for an existing feature.
- Copilot Studio agents now support 10 more languages. Minor: the same feature in more places.
- A model in Azure OpenAI becomes available in two more Azure regions. Minor: more regions.
- Dynamics 365 Customer Service: the case form loads faster and has a cleaner layout. Minor: speed and layout.
- Power Automate previews copying actions between flows. Minor: a small convenience, in preview.
- Azure Functions supports a newer Python version. Minor: a version update.
- Dataverse search returns results faster and shows more columns. Minor: an improvement to something existing.
- Microsoft Sentinel adds five new data connectors. Minor: more options.
- Dynamics 365 Field Service mobile app: offline mode now also syncs photos. Minor: extends an existing feature.
- OneLake shortcuts support two more storage sources. Minor: more options.
- Logic Apps adds new templates for common workflows. Minor: a convenience.

Tricky cases:
- A new model family is major; a new version of an existing model is minor.
- A round-up post ("What's new this month"): label by what the topic is about. A new agent from the round-up is \
major; its collection of small changes is minor.
- A price, licence or end-of-support change is major even when nothing new is added."""


def rules_text(history_days: int) -> str:
    return RULES.format(history_days=history_days)


def history_block(history: list[dict], history_days: int) -> str:
    """The topics made in the last `history_days` days, one line each (date | name | brief), for the model's input.
    Only for telling new from already known: they are never items to choose from."""
    lines = [f"<history> Topics already made in the last {history_days} days (newest first). They are not items to "
             "choose from; use them only to tell a new update from one already known."]
    for h in history[:MAX_HISTORY_TOPICS]:
        brief = " ".join(str(h.get("short_brief") or "").split())[:MAX_HISTORY_BRIEF_CHARS]
        lines.append(f"- {h.get('date') or 'unknown date'} | {h.get('topic_name')} | {brief}")
    if len(lines) == 1:
        lines.append("(none)")
    lines.append("</history>")
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------ the windows

def ist_day(moment: datetime) -> date:
    """The calendar day (IST) of a moment; a date-only value (midnight UTC) stays on its own day."""
    return moment.astimezone(IST).date()


def window_start(today: date, days: int) -> datetime:
    """The first moment that counts for a window of `days` whole days back from `today` (IST): on 11 Dec, a 7-day
    window starts on 4 Dec at 00:00 IST."""
    return datetime.combine(today - timedelta(days=days), time.min, tzinfo=IST)


def first_published(dates: Iterable[datetime | None]) -> date | None:
    """A topic's date: its earliest article's day (IST), the day the news came out."""
    days = [ist_day(d) for d in dates if d is not None]
    return min(days) if days else None


def apply(topics: list[dict], today: date, major_days: int, minor_days: int, boost: int) -> tuple[list[dict], list[dict]]:
    """(topics inside their window, with the major boost added to their score; topics left out, each {title, url,
    reason}). A topic's date is `_first_published`; its label is `update_type`."""
    kept, left_out = [], []
    for t in topics:
        kind = t.get("update_type")
        days = major_days if kind == MAJOR else minor_days
        first = t.get("_first_published")
        earliest = today - timedelta(days=days)
        if first is None or first < earliest:
            when = first.isoformat() if first else "an unknown date"
            left_out.append({
                "title": t["topic_name"], "url": t["source_link"],
                "reason": f"{LABELS.get(kind, 'Update')} first published on {when}, older than {days} days "
                          f"(the window starts on {earliest.isoformat()}).",
            })
            continue
        if kind == MAJOR and boost:
            t = {**t, "score": min(100, t["score"] + boost), "_model_score": t["score"]}
        kept.append(t)
    return kept, left_out
