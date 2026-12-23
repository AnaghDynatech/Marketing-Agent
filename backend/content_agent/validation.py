"""Pure, dependency-free rules for the Content Agent's output - no network
calls, no DB, so these are unit-tested directly rather than through a mocked
LLM call.

Two separate concerns live here:
- Structural validation: hook-fold length, paragraph shape, banned openers/
  closings, hashtag relevance.
- The evidence check: every `facts_used` snippet a version claims to be
  grounded on must actually appear in the source text. Snippets that don't
  are never silently dropped or rewritten - they're surfaced as a warning
  (see content_agent.llm_client.generate_versions) so a human reviews them.

The fold-length constants are the one place these numbers are defined;
`GET /content/config` (app/routers/content.py) exposes them so the frontend
never hardcodes a second copy.
"""
from __future__ import annotations

import re

MAX_CAPTION_CHARS = 3000  # LinkedIn's hard limit
FOLD_DESKTOP_CHARS = 200  # roughly where LinkedIn's "see more" cuts a post on desktop
FOLD_MOBILE_CHARS = 140   # same, on mobile
MAX_IMAGE_TEXT_WORDS = 36  # a headline (up to 14 words) plus a supporting line (up to 20) - see
# content_agent.llm_client.image_text_from. 14 was too tight: a headline alone can already use
# the full 14-word layout limit, so a second line never fit and got cut off mid-sentence.
MAX_HASHTAGS_CEILING = 8  # a sanity cap, not a target - relevance is what decides the real count
MAX_PARAGRAPH_SENTENCES = 3
MIN_PARAGRAPHS = 2
PARAGRAPH_SPLIT_MAX = 2  # blocks one paragraph may become when only it is changed (replace_paragraph)

_HASHTAG_CLEAN_RE = re.compile(r"[^A-Za-z0-9]")
_CAMEL_WORD_RE = re.compile(r"[A-Z]+(?![a-z])|[A-Z][a-z0-9]*|[a-z0-9]+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_WHITESPACE_RE = re.compile(r"\s+")
_PARAGRAPH_BREAK_RE = re.compile(r"\n\s*\n")  # a blank line (one with only spaces counts too)

_BOILERPLATE_OPENER_RE = re.compile(
    r"^(this (blog|post|article|video|e-?book|episode|resource|guide)\s+"
    r"(introduces|discusses|explains|covers|explores|shows|highlights|summarizes)"
    r"|learn how|explore how|watch how)",
    re.IGNORECASE,
)

_GENERIC_CLOSING_RE = re.compile(
    r"(review these updates|evaluate your options|let us know your thoughts)\s*[.!]?\s*$",
    re.IGNORECASE,
)


def normalize_for_match(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip().lower()


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]


def paragraphs(text: str) -> list[str]:
    """The blocks of a caption, separated by a blank line. People count them the same way (the first line, the hook,
    is paragraph 1): the Assistant's numbered captions and the Assistant page's Post tab use this."""
    return [p.strip() for p in _PARAGRAPH_BREAK_RE.split(text or "") if p.strip()]


def numbered_paragraphs(text: str) -> str:
    """A caption with its paragraphs numbered as people count them: "[1] the hook", then one line per block."""
    return "\n".join(f"[{n}] {' '.join(p.split())}" for n, p in enumerate(paragraphs(text), start=1))


def numbered_caption(text: str, limit: int) -> str:
    """A caption for the Assistant to read: a heading that says how paragraphs are counted, then the numbered
    paragraphs, cut at `limit` characters."""
    body = numbered_paragraphs(text)
    if len(body) > limit:
        body = body[: limit - 1].rstrip() + "…"
    return "Caption, by paragraph ([1] is the first line; every block counts):\n" + (body or "(empty)")


def replace_paragraph(caption: str, number: int, reply: str) -> str | None:
    """`caption` with paragraph `number` (1 = the first line; every block counts) replaced by `reply`, the new text of
    that paragraph (1 to PARAGRAPH_SPLIT_MAX blocks). The other paragraphs stay word for word. If the reply holds other
    paragraphs of the caption too (the whole caption came back), only the part that differs is taken. None when the
    reply can't be fitted in without changing another paragraph."""
    old = paragraphs(caption)
    new = paragraphs(reply)
    k = number - 1
    if not 0 <= k < len(old) or not new:
        return None

    def same(a: str, b: str) -> bool:
        return normalize_for_match(a) == normalize_for_match(b)

    others = [p for i, p in enumerate(old) if i != k]

    def copies(blocks: list[str]) -> bool:
        return any(same(p, o) for p in blocks for o in others)

    if copies(new):
        if len(new) == len(old):
            new = [new[k]]  # the whole caption came back: take paragraph k (any drift elsewhere is dropped)
        else:
            # Context came back around the new text: the paragraphs just before k and just after it, copied.
            before, after = old[:k], old[k + 1:]
            m = next((m for m in range(min(k, len(new)), 0, -1)
                      if all(same(a, b) for a, b in zip(new[:m], before[k - m:]))), 0)
            rest = new[m:]
            t = next((t for t in range(min(len(after), len(rest)), 0, -1)
                      if all(same(a, b) for a, b in zip(rest[len(rest) - t:], after[:t]))), 0)
            new = rest[: len(rest) - t]
            if copies(new):
                return None
    if not new or len(new) > PARAGRAPH_SPLIT_MAX:
        return None
    return "\n\n".join(old[:k] + new + old[k + 1:])


def normalize_hashtag(raw: str) -> str:
    cleaned = _HASHTAG_CLEAN_RE.sub("", raw)
    return f"#{cleaned}" if cleaned else ""


def normalize_hashtags(raw: list) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for tag in raw:
        tag = normalize_hashtag(str(tag))
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            out.append(tag)
    return out[:MAX_HASHTAGS_CEILING]


def camel_words(tag: str) -> list[str]:
    """The words a hashtag is made of, split on CamelCase ("#CopilotStudio" -> ["Copilot", "Studio"])."""
    return _CAMEL_WORD_RE.findall(tag.lstrip("#"))


def is_hashtag_relevant(tag: str, topic_text: str) -> bool:
    """A hashtag is "closely related" to the topic when every word that
    makes it up (split on CamelCase, e.g. "CopilotManagedRuntime" ->
    ["Copilot", "Managed", "Runtime"]) actually appears in the topic's own
    text. This is the checkable version of "only apply hashtags that are
    highly relevant to the topic" - an LLM can't honestly produce a
    calibrated relevance percentage, but code CAN verify the words are
    really there, which is what a human means by "closely related" in
    practice. Single short, meaningless fragments (len < 3) are ignored so
    they don't block an otherwise-relevant tag."""
    raw_words = camel_words(tag)
    if not raw_words:
        return False
    # A name the topic uses as one word (BigQuery, OneLake, SharePoint) is relevant as it stands; splitting it into
    # "Big" + "Query" would wrongly drop it.
    if re.search(rf"\b{re.escape(tag.lstrip('#'))}\b", topic_text, re.IGNORECASE):
        return True
    # For a multi-word tag, ignore trivial 1-2 letter fragments (camelCase
    # splitting can produce these) - but a single-word tag (e.g. "#IT",
    # "#AI") must still be checked in full, short or not.
    if len(raw_words) > 1:
        words = [w for w in raw_words if len(w) >= 3] or raw_words
    else:
        words = raw_words
    # Word-boundary match, not substring: a short word like "IT" or "AI"
    # would otherwise false-match inside "benefits" or "said".
    return all(re.search(rf"\b{re.escape(w)}\b", topic_text, re.IGNORECASE) for w in words)


def filter_relevant_hashtags(hashtags: list[str], topic_text: str) -> tuple[list[str], list[str]]:
    """Returns (kept, dropped) - dropped ones weren't closely tied to the
    topic's own text, so they're removed rather than kept "just in case"."""
    kept, dropped = [], []
    for tag in hashtags:
        (kept if is_hashtag_relevant(tag, topic_text) else dropped).append(tag)
    return kept, dropped


def verify_facts(facts_used: list, source_text: str) -> list[str]:
    """Returns the subset of `facts_used` snippets that do NOT appear
    (case-insensitive, whitespace-normalized) in `source_text`."""
    normalized_source = normalize_for_match(source_text)
    unsupported = []
    for snippet in facts_used:
        snippet = str(snippet).strip()
        if not snippet:
            continue
        if normalize_for_match(snippet) not in normalized_source:
            unsupported.append(snippet)
    return unsupported


def check_hook_fold(caption: str, fold_chars: int = FOLD_DESKTOP_CHARS) -> bool:
    """True if the first sentence (the hook) ends within the fold."""
    first = sentences(caption)[:1]
    if not first:
        return False
    end = caption.find(first[0]) + len(first[0])
    return end <= fold_chars


def check_paragraph_shape(caption: str) -> list[str]:
    problems = []
    paras = paragraphs(caption)
    if len(paras) < MIN_PARAGRAPHS:
        problems.append(
            f"has only {len(paras)} paragraph(s) (separated by a blank line) - needs at least "
            f"{MIN_PARAGRAPHS}"
        )
    for p in paras:
        n = len(sentences(p))
        if n > MAX_PARAGRAPH_SENTENCES:
            problems.append(f"a paragraph has {n} sentences - keep each paragraph to at most {MAX_PARAGRAPH_SENTENCES}")
    return problems


def trim_chars(text: str, max_chars: int) -> str:
    """Last-resort trim: cut to the limit, then back off to the end of the
    last full sentence if there is one in the second half, else the last
    full word - so a trim never ends mid-word or mid-sentence."""
    if len(text) <= max_chars:
        return text
    cut = text[: max_chars - 1]
    last_end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if last_end >= len(cut) // 2:
        return cut[: last_end + 1]
    return cut.rsplit(" ", 1)[0].rstrip(",;:- ") + "."


def trim_words(text: str, max_words: int) -> str:
    """Cuts to the word limit (never mid-word - it only ever keeps whole
    words to begin with). If a full sentence ends within the kept words,
    backs off to there instead, so a trim never ends mid-sentence either -
    e.g. trimming a multi-line "headline\\nsupporting line" string drops
    the whole unfinished second line rather than showing it cut off,
    exactly like trim_chars already does for a plain caption."""
    words = text.split()
    if len(words) <= max_words:
        return text
    # text.split()/" ".join() collapses any newline between words to a
    # single space, so a line boundary is only recoverable via its own
    # terminal punctuation - which is what lets this drop a whole
    # unfinished second line instead of showing it cut off.
    cut = " ".join(words[:max_words])
    last_end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if last_end == -1 and cut[-1] in ".!?":
        last_end = len(cut) - 1
    if last_end >= len(cut) // 2:
        return cut[: last_end + 1].rstrip()
    return cut


def check_single_caption(caption: str) -> list[str]:
    """The same structural checks `check_versions` applies per-item, for a
    single caption on its own (used by Edit, which produces one version at a
    time, not a batch to cross-compare for duplicate sentences)."""
    problems: list[str] = []
    if _BOILERPLATE_OPENER_RE.match(caption):
        problems.append(
            'starts with a banned generic opener ("This blog introduces...", "Learn how...", etc.)'
        )
    if _GENERIC_CLOSING_RE.search(caption):
        problems.append(
            'ends with a generic closing ("review these updates" / "evaluate" / '
            '"let us know your thoughts")'
        )
    if not check_hook_fold(caption):
        problems.append(f"opening sentence does not end within the first {FOLD_DESKTOP_CHARS} characters")
    problems.extend(check_paragraph_shape(caption))
    return problems


def check_versions(
    raw_versions: list,
    version_count: int,
    source_text: str,
    is_first_attempt: bool,
) -> tuple[list[dict], list[str]]:
    """Validates the model's raw version list against every structural rule.

    Returns (kept, problems). `kept` always has one entry per usable raw
    version (even ones with unsupported facts - those aren't dropped, just
    flagged) so the caller can persist them with warnings once no retry is
    left. `problems` drives the retry decision.
    """
    problems: list[str] = []
    kept: list[dict] = []
    sentence_owner: dict[str, int] = {}

    for i, v in enumerate(raw_versions[:version_count]):
        slot = i + 1
        if not isinstance(v, dict):
            problems.append(f"version {slot} was not an object")
            continue

        cap = str(v.get("caption", "")).strip()
        img = str(v.get("image_text", "")).strip()
        desc = str(v.get("post_description", "")).strip()
        facts_used = v.get("facts_used")
        if not cap or not img or not desc or not isinstance(facts_used, list):
            problems.append(
                f"version {slot} has an empty caption, image_text, post_description or facts_used"
            )
            continue

        if _BOILERPLATE_OPENER_RE.match(cap):
            problems.append(
                f"version {slot} starts with a banned generic opener "
                f'("This blog introduces...", "Learn how...", etc.) - rewrite it as a direct post'
            )
        if _GENERIC_CLOSING_RE.search(cap):
            problems.append(
                f'version {slot} ends with a generic closing ("review these updates" / "evaluate" / '
                f'"let us know your thoughts") - write a specific call to action tied to this topic'
            )
        if not check_hook_fold(cap):
            problems.append(
                f"version {slot}'s opening sentence does not end within the first {FOLD_DESKTOP_CHARS} "
                f"characters - shorten the hook"
            )
        problems.extend(f"version {slot} {p}" for p in check_paragraph_shape(cap))

        for sentence in sentences(cap)[1:]:
            if len(sentence.split()) < 6:
                continue
            key = sentence.strip(" .!?").lower()
            owner = sentence_owner.get(key)
            if owner is not None and owner != slot:
                # Quote it: the model must see WHICH sentence to reword (a closing line is the usual one).
                problems.append(
                    f'version {slot} repeats a sentence nearly identical to version {owner} ("{sentence.strip()}") - '
                    f"restate that point in different words"
                )
            else:
                sentence_owner[key] = slot

        unsupported = verify_facts(facts_used, source_text) if source_text else []
        if unsupported and is_first_attempt:
            problems.append(
                f"version {slot} claims facts not found in the source material: {unsupported} - "
                f"remove them or replace with ones that are actually in the source"
            )

        kept.append(
            {
                "idx": i,
                "caption": cap,
                "image_text": img,
                "post_description": desc,
                "facts_used": [str(f) for f in facts_used],
                "unsupported_snippets": unsupported,
            }
        )

    return kept, problems
