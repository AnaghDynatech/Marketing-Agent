"""Days in IST for the Research Agent: the article age limit (only articles from the last `max_article_age_days`
days are read, counted back in whole IST days from the day of the run) and the day a topic's news came out (its
earliest article, shown in the <history> list of topics already made, topic_history.py)."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable

IST = timezone(timedelta(hours=5, minutes=30))


def ist_day(moment: datetime) -> date:
    """The calendar day (IST) of a moment; a date-only value (midnight UTC) stays on its own day."""
    return moment.astimezone(IST).date()


def window_start(today: date, days: int) -> datetime:
    """The first moment that counts for a window of `days` whole days back from `today` (IST): on 11 Dec, a 14-day
    window starts on 27 Nov at 00:00 IST."""
    return datetime.combine(today - timedelta(days=days), time.min, tzinfo=IST)


def first_published(dates: Iterable[datetime | None]) -> date | None:
    """A topic's date: its earliest article's day (IST), the day the news came out."""
    days = [ist_day(d) for d in dates if d is not None]
    return min(days) if days else None
