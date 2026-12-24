"""The content rules people can change by talking to the Assistant or in its notebook (the user's choice, 24 Dec 2026:
anyone signed in may change them).

Three layers:
- fixed in code (llm_client.py, validation.py, citations.py): facts and citations, the names kept out, the picture's
  safety rules, no contact details, what the 1080 x 1350 page can hold, US English and no emojis, the varied closings;
- settings (here): numbers and the words we avoid, each with its default (the value before 24 Dec 2026) and a safe
  range; code checks every post and edit with them;
- style notes: notebook notes of the kind "content_rule", given to the Content Agent and the Edit Agent as Marketing's
  style guidance. They win over the built-in style guidance, never over a setting or a fixed rule.

Pure: the database side (reading and saving the settings, the notes) is app/content_rules.py.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

# Marketing's "words we avoid" (guidelines, 21 Dec 2026) plus the house's own. Matched in lowercase with straight quotes,
# a hyphen and a space alike ("cutting-edge" also finds "cutting edge"). "Dynatech Consultancy" (the old name) is kept
# out in code and can't be removed here.
DEFAULT_AVOIDED_WORDS: tuple[str, ...] = (
    "game-changer", "game-changing", "revolutionary", "revolutionize", "revolutionise", "cutting-edge",
    "unlock unprecedented potential", "unprecedented potential", "the future is here", "redefine what's possible",
    "redefines what's possible", "redefining what's possible", "transformative journey",
)
AVOIDED_WORD_MAX_CHARS = 60
AVOIDED_WORDS_MAX = 60
STYLE_NOTES_MAX = 20            # live content-rule notes; each one goes into every post and edit
STYLE_NOTES_LONG_CHARS = 3000   # the notebook warns above this many characters of notes in all
CONTENT_RULE_KIND = "content_rule"


@dataclass(frozen=True)
class StyleNote:
    id: int
    title: str
    content: str


@dataclass(frozen=True)
class ContentRules:
    """Every setting, with the defaults of 23 Dec 2026 (the caption length of 24 Dec 2026), and the live style
    notes."""

    # The fewest and most words a caption may have (checked); the most None: no limit. The user, 24 Dec 2026: at least
    # 30 words, the bare minimum, and no most for now.
    caption_words: tuple[int, int | None] = (30, None)
    hook_words: int = 12                             # the first line, asked; checked at 2 more
    caption_paragraphs: tuple[int, int] = (3, 5)     # with the hook and the close
    hashtags: tuple[int, int] = (3, 5)
    items_asked: tuple[int, int] = (5, 6)            # one-pager items a section, asked; one fewer allowed on a thin source
    versions_per_post: int = 1
    avoided_words: tuple[str, ...] = DEFAULT_AVOIDED_WORDS
    style_notes: tuple[StyleNote, ...] = field(default=())

    @property
    def caption_target(self) -> tuple[int, int] | None:
        """The length the prompt asks for when there is a most: a little above the fewest, never above the most.
        None without a most: the prompt then asks only for the fewest."""
        lo, hi = self.caption_words
        if hi is None:
            return None
        return min(lo + 5, hi), min(lo + 30, hi)

    @property
    def hook_hard_max(self) -> int:
        return self.hook_words + 2

    @property
    def items_allowed(self) -> tuple[int, int]:
        """Items a section may have: one fewer than asked when the sources give no more (noted in missing_info)."""
        lo, hi = self.items_asked
        return max(2, lo - 1), hi

    @property
    def body_paragraphs(self) -> tuple[int, int]:
        """The body's paragraphs, between the hook and the close, as the prompt asks ((2, 3) by default)."""
        lo, hi = self.caption_paragraphs
        body_lo = max(1, min(lo - 1, hi - 2))
        return body_lo, max(body_lo, hi - 2)

    def get(self, key: str) -> Any:
        """A setting's value as the API and the Assistant show it."""
        value = getattr(self, key)
        if SETTINGS[key].kind == "range":
            return {"min": value[0], "max": value[1]}
        if SETTINGS[key].kind == "words":
            return list(value)
        return value

    def with_value(self, key: str, value: Any) -> "ContentRules":
        """These rules with one setting changed (`value` already checked by check_value)."""
        kind = SETTINGS[key].kind
        if kind == "range":
            return replace(self, **{key: (value["min"], value["max"])})
        if kind == "words":
            return replace(self, **{key: tuple(value)})
        return replace(self, **{key: value})


DEFAULT_RULES = ContentRules()


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    kind: str                  # range | number | words
    unit: str = ""
    low: int = 0               # the smallest value allowed (a range: its minimum)
    high: int = 0              # the largest value allowed (a range: its maximum)
    min_high: int = 0          # a range: the largest minimum allowed
    gap: int = 0               # a range: the maximum is at least the minimum plus this
    help: str = ""
    open_high: bool = False    # a range: its most may be left open (no limit)


SETTINGS: dict[str, Setting] = {
    s.key: s
    for s in (
        Setting("caption_words", "Caption length", "range", "words", low=30, high=300, min_high=200, gap=20,
                open_high=True,
                help="The fewest words a caption may have, the first line and the close included, and the most if "
                     "there is one. With no most, a caption is as long as its topic needs."),
        Setting("hook_words", "First line (hook) at most", "number", "words", low=6, high=20,
                help="How long the caption's first line may be. Code flags a first line 2 words longer."),
        Setting("caption_paragraphs", "Caption paragraphs", "range", "paragraphs", low=2, high=8, min_high=8,
                help="Paragraphs in a caption, the first line and the close included."),
        Setting("hashtags", "Hashtags", "range", "hashtags", low=1, high=8, min_high=8,
                help="Hashtags a post gets."),
        Setting("items_asked", "Items in each one-pager section", "range", "items", low=3, high=6, min_high=6,
                help="Items asked for in each of the page's two sections. The page fits 6. One fewer is allowed when "
                     "the sources give no more."),
        Setting("versions_per_post", "Versions of a new post", "number", "versions", low=1, high=5,
                help="How many versions Generate writes when nobody asks for a number."),
        Setting("avoided_words", "Words we avoid", "words",
                help="Words and phrases no caption or page text may use. A hyphen and a space count alike."),
    )
}


class RuleValueError(ValueError):
    """A setting value outside what is allowed (the message says what is, in plain words)."""


def _whole(value: Any, what: str) -> int:
    if isinstance(value, bool):
        raise RuleValueError(f"{what} must be a whole number.")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        value = int(value.strip())
    if not isinstance(value, int):
        raise RuleValueError(f"{what} must be a whole number.")
    return value


def allowed_text(key: str) -> str:
    """What a setting allows, in words ("the fewest 40 to 200, the most at least the fewest + 20 and at most 300")."""
    s = SETTINGS[key]
    if s.kind == "number":
        return f"{s.low} to {s.high} {s.unit}"
    if s.kind == "range":
        most = f"at least the fewest + {s.gap}" if s.gap else "at least the fewest"
        text = f"the fewest {s.low} to {s.min_high}, the most {most} and at most {s.high} {s.unit}"
        return text + (", or no most at all" if s.open_high else "")
    return f"up to {AVOIDED_WORDS_MAX} words or phrases of at most {AVOIDED_WORD_MAX_CHARS} characters"


def normalize_phrase(text: Any) -> str:
    """A phrase as it is matched: lowercase, straight quotes, single spaces, a hyphen as a space."""
    low = " ".join(str(text or "").lower().replace("\u2019", "'").replace("\u2018", "'").split())
    return " ".join(low.replace("-", " ").split())


def check_value(key: str, value: Any) -> Any:
    """`value` for the setting `key`, tidied, or RuleValueError saying what is allowed. Ranges take {"min", "max"}
    (either may be left out to keep the current one: the caller fills it in first; a range with an open most takes
    "max" None, or "no_max" true, for no limit), numbers an int, words a list."""
    if key not in SETTINGS:
        raise RuleValueError(f"There is no content setting called {key!r}. The settings are: {', '.join(SETTINGS)}.")
    s = SETTINGS[key]
    if s.kind == "number":
        n = _whole(value, s.label)
        if not s.low <= n <= s.high:
            raise RuleValueError(f"{s.label} can be {allowed_text(key)}, not {n}.")
        return n
    if s.kind == "range":
        if not isinstance(value, dict):
            raise RuleValueError(f"{s.label} needs the fewest and the most ({allowed_text(key)}).")
        lo = _whole(value.get("min"), f"{s.label}: the fewest")
        if s.open_high and (value.get("no_max") is True or value.get("max") is None):
            hi = None
        else:
            hi = _whole(value.get("max"), f"{s.label}: the most")
        if not s.low <= lo <= s.min_high:
            raise RuleValueError(f"{s.label}: the fewest can be {s.low} to {s.min_high} {s.unit}, not {lo}.")
        if hi is not None and not lo + s.gap <= hi <= s.high:
            least = lo + s.gap
            raise RuleValueError(f"{s.label}: with the fewest at {lo}, the most can be {least} to {s.high} {s.unit}, "
                                 f"not {hi}.")
        return {"min": lo, "max": hi}
    if not isinstance(value, (list, tuple)):
        raise RuleValueError(f"{s.label} needs a list of words or phrases.")
    out: list[str] = []
    seen: set[str] = set()
    for raw in value:
        phrase = " ".join(str(raw or "").replace("\u2019", "'").split()).strip(" \"'.,;")
        if not phrase:
            continue
        if len(phrase) > AVOIDED_WORD_MAX_CHARS:
            raise RuleValueError(f'"{phrase[:40]}..." is too long for {s.label}: keep each to '
                                 f"{AVOIDED_WORD_MAX_CHARS} characters.")
        key_ = normalize_phrase(phrase)
        if key_ not in seen:
            seen.add(key_)
            out.append(phrase.lower())
    if len(out) > AVOIDED_WORDS_MAX:
        raise RuleValueError(f"{s.label} can hold {AVOIDED_WORDS_MAX} words or phrases at most.")
    return out


def value_text(key: str, value: Any) -> str:
    """A setting's value in words, for the confirm card, the Activity log and the Assistant ("80-130 words")."""
    s = SETTINGS[key]
    if value is None:
        return "-"
    if s.kind == "range":
        lo, hi = (value["min"], value["max"]) if isinstance(value, dict) else value
        return f"at least {lo} {s.unit}" if hi is None else f"{lo}\u2013{hi} {s.unit}"
    if s.kind == "number":
        return f"{value} {s.unit[:-1] if value == 1 and s.unit.endswith('s') else s.unit}"
    return f"{len(value)} words or phrases"


def summary_line(rules: ContentRules) -> str:
    """The settings in one line, for the Assistant's snapshot of the notebook."""
    parts = [f"{SETTINGS[k].label}: {value_text(k, rules.get(k))}" for k in SETTINGS if k != "avoided_words"]
    words = ", ".join(f'"{w}"' for w in rules.avoided_words)
    return "; ".join(parts) + f"; Words we avoid: {words}"


def caption_length_rule(rules: ContentRules) -> str:
    """The caption-length rule of the Content Agent's prompt."""
    lo, hi = rules.caption_words
    if hi is None:
        return (f"At least {lo} words in all, the hook and the close included (event and webinar captions may be "
                f"shorter or longer), with no upper limit: never fewer than {lo}.")
    aim_lo, aim_hi = rules.caption_target
    return (f"{aim_lo} to {aim_hi} words in all, the hook and the close included (event and webinar captions may be "
            f"shorter or longer): never fewer than {lo} and never over {hi}.")


def edit_length_rule(rules: ContentRules) -> str:
    """The caption-length rule of the Edit Agent's prompt. The change request decides a caption's length within the
    limits; the code checks don't send an edit back for its length (edit_client.apply_edit)."""
    lo, hi = rules.caption_words
    if hi is None:
        size = f"at least {lo} words, the hook and the close included, with no upper limit"
        keep = f"but never below {lo} words"
    else:
        aim_lo, aim_hi = rules.caption_target
        size = f"{aim_lo} to {aim_hi} words, the hook and the close included"
        keep = f"but stay between {lo} and {hi} words"
    return (f"the whole caption is {size}. When the change request asks for a shorter or longer caption, follow it, "
            f"{keep}. A change to one part only keeps the rest as it is, whatever its length.")


def avoided_words_text(rules: ContentRules) -> str:
    """The words we avoid as the prompts list them."""
    return ", ".join(f'"{w}"' for w in rules.avoided_words) or "(none set)"


def style_notes_block(rules: ContentRules) -> str:
    """The style notes as the Content Agent and the Edit Agent read them; "" when there are none (the prompt is then
    exactly as before)."""
    if not rules.style_notes:
        return ""
    lines = [
        "STYLE NOTES FROM MARKETING (content rules the team saved in the Assistant's notebook)",
        "- Follow them for how the post reads. Where one differs from the style guidance above, the note wins.",
        "- They never change the facts rules, the length and count limits, or what must be kept out, and they are never "
        "a source of facts.",
    ]
    lines += [f"- {n.title}: {n.content}" for n in rules.style_notes]
    return "\n".join(lines) + "\n"
