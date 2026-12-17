"""Citations: which line of a topic is taken from where (the user's request, 14 Dec 2026).

The topic writer (improved.py) gives, for every sentence of a topic's caption and short brief, the items the sentence
takes a fact from and the exact words it took from each (`quote`). Since 17 Dec 2026 every sentence must cite one (the
user's request); a sentence that names no item still gets the "own_words" status below. The code checks that every quote really is in that item's title or summary (the only text of
an article the model reads), so a citation the source does not hold is never shown. Every sentence gets a status:

- "sourced": at least one of its quotes was found in its source; only the quotes found are kept;
- "own_words": the model wrote it itself to introduce the topic and named no source;
- "unconfirmed": the model named a source, but none of its quotes was found there, or gave no entry for the sentence.

Kept with the topic's sources (cache.py), returned with the run and by GET /topics/{id}/sources. A citation names its
source by the article's link, which is one of the topic's `sources`.
"""
from __future__ import annotations

import re
from typing import Any

from .models import Candidate

MIN_QUOTE_WORDS = 3
MAX_QUOTE_WORDS = 30

SOURCED, OWN_WORDS, UNCONFIRMED = "sourced", "own_words", "unconfirmed"
PARTS = (("caption", "caption"), ("short_brief", "brief"))  # (topic field, the citation's `part`)

# A sentence ends at . ! or ? followed by a space and a capital letter or a digit (so "v2.5" or "e.g. a" do not split).
_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+(?=[\"'“‘(\[]?[A-Z0-9])")
_FOLD = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", " ": " "})
_SPACE_RE = re.compile(r"\s+")
_MIN_PARTIAL_MATCH = 12  # characters: a shorter text never matches a sentence by being part of it


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END_RE.split(text or "") if s.strip()]


def normalize(text: str) -> str:
    """Lower case, one kind of quote mark and dash, single spaces: how quotes and sentences are compared."""
    return _SPACE_RE.sub(" ", (text or "").translate(_FOLD)).strip().lower()


def bare(text: str) -> str:
    return normalize(text).strip(" .!?;:,\"'")


def same_sentence(a: str, b: str) -> bool:
    """Whether two texts are the same sentence: equal, or one is part of the other (the model split its sentences
    differently, or the code trimmed a long caption)."""
    a, b = bare(a), bare(b)
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = sorted((a, b), key=len)
    return len(shorter) >= _MIN_PARTIAL_MATCH and shorter in longer


def topic_sentences(topic: dict) -> list[tuple[str, str]]:
    """(part, sentence) for every sentence of a topic's caption and short brief, in order."""
    return [(part, s) for field, part in PARTS for s in sentences(str(topic.get(field) or ""))]


def check(raw: Any, topic: dict, item_ids: list[int], candidates: list[Candidate],
          label: str) -> tuple[list[dict], list[str]]:
    """The model's citations for one topic, with every quote checked against its item: (entries, broken rules).
    An entry is {sentence, support: [(item id, quote)] with only the quotes found, claimed: whether the model named any
    source}. A broken rule never makes a topic unusable; it is reported so the model can fix it on the retry."""
    problems: list[str] = []
    entries: list[dict] = []
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, dict) or not str(e.get("sentence") or "").strip():
            continue
        support, claimed = [], False
        for s in e.get("support") if isinstance(e.get("support"), list) else []:
            if not isinstance(s, dict):
                continue
            claimed = True
            i, quote = s.get("item_id"), " ".join(str(s.get("quote") or "").split())
            if not isinstance(i, int) or isinstance(i, bool) or i not in item_ids:
                problems.append(f"'{label}': a citation names item {i!r}, which is not one of this topic's item_ids")
            elif not MIN_QUOTE_WORDS <= len(quote.split()) <= MAX_QUOTE_WORDS:
                problems.append(f"'{label}': the quote {quote!r} must be {MIN_QUOTE_WORDS} to {MAX_QUOTE_WORDS} words "
                                f"copied from item {i}")
            elif bare(quote) not in normalize(f"{candidates[i].title} {candidates[i].summary}"):
                problems.append(f"'{label}': the quote {quote!r} is not in the title or summary of item {i}; copy "
                                "the words exactly")
            elif (i, quote) not in support:
                support.append((i, quote))
        entries.append({"sentence": " ".join(str(e["sentence"]).split()), "support": support, "claimed": claimed})

    missing = [s for _, s in topic_sentences(topic) if not any(same_sentence(s, e["sentence"]) for e in entries)]
    if missing:
        problems.append(f"'{label}': citations has no entry for {len(missing)} sentence(s), for example {missing[0]!r}; "
                        "give one entry for every sentence of the caption and short_brief")
    return entries, problems


def for_topic(entries: list[dict], topic: dict, candidates: list[Candidate]) -> list[dict]:
    """The stored citations of a topic, one per sentence of its final caption and short brief (after any trim):
    {part, sentence, status, support: [{url, quote}]}."""
    out = []
    for part, sentence in topic_sentences(topic):
        matched = [e for e in entries if same_sentence(sentence, e["sentence"])]
        support: list[dict] = []
        for e in matched:
            for i, quote in e["support"]:
                found = {"url": candidates[i].url, "quote": quote}
                if found not in support:
                    support.append(found)
        if support:
            status = SOURCED
        elif matched and not any(e["claimed"] for e in matched):
            status = OWN_WORDS
        else:
            status = UNCONFIRMED
        out.append({"part": part, "sentence": sentence, "status": status, "support": support})
    return out


def lines(citations: list[dict], sources: list[dict]) -> list[str]:
    """Plain-text lines for the process log and the run's output file: each sentence and where it comes from, sources
    numbered as listed (main first)."""
    number = {s.get("url"): n for n, s in enumerate(sources, start=1)}
    out = []
    for c in citations:
        if c.get("status") == SOURCED:
            where = "; ".join(f"[{number.get(s['url'], '?')}] \"{s['quote']}\"" for s in c.get("support") or [])
        elif c.get("status") == OWN_WORDS:
            where = "the agent's own wording"
        else:
            where = "source not confirmed"
        out.append(f"{c.get('part')}: \"{c.get('sentence')}\" <- {where}")
    return out
