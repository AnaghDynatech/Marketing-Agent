"""The house date format seen on the published images ("21st July, 2026": zero-padded day, ordinal suffix,
full month name, comma, year - findings X2).

The format is a rule, not hard-coded text: `format_house_date` is for dates the system formats itself, and
`date_warning` only reports a date written another way. Text from the Content Agent is never rewritten.
"""
from __future__ import annotations

import datetime as dt
import re

_MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
_MONTH_WORD = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_WEEKDAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"

HOUSE_DATE_RE = re.compile(r"\b\d{2}(?:st|nd|rd|th) (?:" + "|".join(_MONTHS) + r"), \d{4}\b")
DATE_LIKE_RE = re.compile(
    rf"\b{_MONTH_WORD}\s+\d|\d(?:st|nd|rd|th)?\s+{_MONTH_WORD}(?:\s|,|$)|\b\d{{4}}-\d{{2}}-\d{{2}}\b|\b{_WEEKDAY}\b",
    re.IGNORECASE,
)
TIME_LIKE_RE = re.compile(r"\b\d{1,2}:\d{2}\s?(?:am|pm)\b", re.IGNORECASE)


def ordinal_suffix(day: int) -> str:
    if 11 <= day % 100 <= 13:
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")


def format_house_date(day: dt.date) -> str:
    return f"{day.day:02d}{ordinal_suffix(day.day)} {_MONTHS[day.month - 1]}, {day.year}"


def is_date_line(text: str) -> bool:
    return bool(DATE_LIKE_RE.search(text) or TIME_LIKE_RE.search(text))


def date_warning(text: str) -> str | None:
    """A warning when a single-day date is not in the house format. Ranges and times are left alone."""
    if not DATE_LIKE_RE.search(text) or HOUSE_DATE_RE.search(text):
        return None
    if re.search(r"\d\s*[-–]\s*\d", text):  # a date range: no house rule observed (findings X4)
        return None
    return f"date {text!r} is not in the house format 'DDth Month, YYYY' (e.g. 21st July, 2026); copied as written"
