"""Shared HTTP helpers for the fetchers.

A browser-like User-Agent is used because several Microsoft properties block the
default python-requests agent; sources that still refuse the request (403, timeout,
layout change) are reported as unreadable for this run rather than crashing the
whole research job, matching the "Research source unreadable" behaviour in the
architecture doc.
"""
from __future__ import annotations

import requests

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)


class FetchError(Exception):
    """A source could not be read this run."""


def get(url: str, timeout: int) -> requests.Response:
    try:
        resp = requests.get(url, timeout=timeout, headers={"User-Agent": _USER_AGENT})
    except requests.RequestException as exc:
        raise FetchError(f"request failed: {exc}") from exc
    if resp.status_code >= 400:
        raise FetchError(f"HTTP {resp.status_code}")
    return resp
