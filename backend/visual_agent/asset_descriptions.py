"""How well an asset's description tells the agents when to use it, and whether it
collides with another asset's name or description.

The Image Prompt and Edit agents only ever see an asset's name, type and description
as plain text (see app.routers.assets). Two assets that read alike, or a description
that says nothing about when to use the file, make them pick the wrong asset or none.
This module is the single place that rule lives: the upload form asks for it while the
user types, and the upload endpoint enforces it. Pure functions, no model calls.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Iterable, Sequence

MAX_DESCRIPTION_LENGTH = 300

# Score bands (0-100).
VAGUE_BELOW = 35  # also the floor: an upload below this is refused
NEEDS_WORK_BELOW = 60
GOOD_BELOW = 80

# Two descriptions this alike are treated as the same description.
DUPLICATE_SIMILARITY = 0.8
# ...and this alike is worth a warning.
SIMILAR_SIMILARITY = 0.5

_STOPWORDS = frozenset(
    "a an and are as at be by for from has have in into is it its of on or our that the their this to "
    "use used using we with your you will can may any all also than then these those when where which who".split()
)
# Words that describe every asset, so they can't tell two of them apart.
_GENERIC = frozenset(
    "logo logos badge badges icon icons image images picture graphic asset assets file brand company "
    "official default version post posts".split()
)
_WHEN_CUES = re.compile(
    r"\b(use|used|using|when|whenever|for posts?|on posts?|posts? about|campaigns?|announcements?|"
    r"launch(?:es)?|events?|stories|story|customers?|partnership|certifications?)\b",
    re.IGNORECASE,
)
_BOUNDARY_CUES = re.compile(r"\b(only|never|not|avoid|except|unless|instead of|don't|do not)\b", re.IGNORECASE)
_NON_WORD = re.compile(r"[^a-z0-9]+")


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def normalize(text: str) -> str:
    """Lower-case, punctuation-free, single-spaced: what two names/descriptions are compared on."""
    return _NON_WORD.sub(" ", (text or "").lower()).strip()


def content_tokens(text: str) -> set[str]:
    """The meaningful words of a text (no filler words), lightly stemmed."""
    return {_stem(w) for w in normalize(text).split() if w and w not in _STOPWORDS}


def similarity(a: str, b: str) -> float:
    """0-1: how alike two descriptions are, by shared meaningful words and by wording."""
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = content_tokens(a), content_tokens(b)
    jaccard = len(ta & tb) / len(ta | tb) if ta and tb else 0.0
    return max(jaccard, SequenceMatcher(None, na, nb).ratio())


@dataclass(frozen=True)
class AssetRef:
    id: int
    name: str
    asset_type: str
    description: str


@dataclass
class Check:
    id: str
    label: str
    passed: bool
    hint: str
    points: int = 0


@dataclass
class Assessment:
    score: int
    level: str  # vague | needs_work | good | strong
    checks: list[Check]
    similar: list[dict] = field(default_factory=list)
    name_conflict: dict | None = None
    duplicate_description: dict | None = None
    blocking: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "score": self.score,
            "level": self.level,
            "checks": [
                {"id": c.id, "label": c.label, "passed": c.passed, "hint": c.hint} for c in self.checks
            ],
            "similar": self.similar,
            "name_conflict": self.name_conflict,
            "duplicate_description": self.duplicate_description,
            "blocking": self.blocking,
            "max_length": MAX_DESCRIPTION_LENGTH,
        }


def level_for(score: int) -> str:
    if score < VAGUE_BELOW:
        return "vague"
    if score < NEEDS_WORK_BELOW:
        return "needs_work"
    if score < GOOD_BELOW:
        return "good"
    return "strong"


def assess(
    name: str,
    description: str,
    others: Iterable[AssetRef] = (),
    asset_type: str = "",
) -> Assessment:
    """Score `description` for the asset called `name`, against the other assets in the library."""
    clean_name = (name or "").strip()
    text = (description or "").strip()
    others = list(others)
    name_norm = normalize(clean_name)

    name_conflict = next(
        ({"id": o.id, "name": o.name} for o in others if name_norm and normalize(o.name) == name_norm), None
    )

    # How alike is this description to each other asset's (same-type assets weigh the same: a logo
    # and a badge can still be confused when the agent reads only the text).
    ranked = sorted(
        ((similarity(text, o.description), o) for o in others if o.description), key=lambda p: p[0], reverse=True
    )
    similar = [
        {
            "id": o.id,
            "name": o.name,
            "asset_type": o.asset_type,
            "description": o.description,
            "similarity": round(sim, 2),
        }
        for sim, o in ranked
        if sim >= SIMILAR_SIMILARITY
    ][:3]
    top_similarity = ranked[0][0] if ranked and text else 0.0
    duplicate = next(
        ({"id": o.id, "name": o.name} for sim, o in ranked if sim >= DUPLICATE_SIMILARITY), None
    )

    desc_tokens = content_tokens(text)
    name_tokens = content_tokens(clean_name)
    distinguishing = {t for t in desc_tokens if t not in name_tokens and t not in _GENERIC}
    in_name = len(desc_tokens & name_tokens) / len(desc_tokens) if desc_tokens else 1.0

    checks: list[Check] = []

    length = len(text)
    length_points = 20 if length >= 60 else 10 if length >= 30 else 0
    checks.append(
        Check(
            "length",
            "Long enough to be clear",
            length >= 60,
            "Write at least a full sentence (about 60 characters).",
            length_points,
        )
    )

    has_when = bool(_WHEN_CUES.search(text))
    checks.append(
        Check(
            "when",
            "Says when to use it",
            has_when,
            "Say which posts it fits, e.g. \"Use on posts about our Microsoft partnership.\"",
            25 if has_when else 0,
        )
    )

    specific_points = 20 if len(distinguishing) >= 4 else 10 if len(distinguishing) >= 2 else 0
    checks.append(
        Check(
            "specific",
            "Names a topic or occasion",
            len(distinguishing) >= 4,
            "Add the topic, product or occasion it belongs to, not just what the file is.",
            specific_points,
        )
    )

    adds_to_name = bool(desc_tokens) and in_name < 0.8
    checks.append(
        Check(
            "adds",
            "Adds more than the name",
            adds_to_name,
            "The name is already there. Say when and where to use it.",
            10 if adds_to_name else 0,
        )
    )

    has_boundary = bool(_BOUNDARY_CUES.search(text))
    checks.append(
        Check(
            "boundary",
            "Says when not to use it",
            has_boundary,
            "Add a limit, e.g. \"Only for…\" or \"Never on…\", so it isn't picked for the wrong post.",
            10 if has_boundary else 0,
        )
    )

    if duplicate:
        unique_points = 0
    elif top_similarity >= SIMILAR_SIMILARITY:
        unique_points = 7
    else:
        unique_points = 15
    checks.append(
        Check(
            "unique",
            "Different from your other assets",
            top_similarity < SIMILAR_SIMILARITY,
            "Say what makes this one different from the asset it resembles.",
            unique_points,
        )
    )

    score = 0 if not text else min(100, sum(c.points for c in checks))
    if duplicate:
        # A copy of another asset's note can't read as "good", whatever else it says.
        score = min(score, NEEDS_WORK_BELOW - 1)

    blocking: list[str] = []
    if name_conflict:
        blocking.append(
            f"Another asset is already named \"{name_conflict['name']}\". Give this one a name that tells them apart."
        )
    if duplicate:
        blocking.append(
            f"This description is almost the same as \"{duplicate['name']}\". "
            "Say what makes this asset different so the agent doesn't confuse them."
        )
    if text and len(text) > MAX_DESCRIPTION_LENGTH:
        blocking.append(f"Keep the description to {MAX_DESCRIPTION_LENGTH} characters or fewer.")
    if text and score < VAGUE_BELOW and not duplicate:
        blocking.append(
            "This description is too vague for the agent to use. Say when this asset should be used and for which posts."
        )

    return Assessment(
        score=score,
        level=level_for(score),
        checks=checks,
        similar=similar,
        name_conflict=name_conflict,
        duplicate_description=duplicate,
        blocking=blocking,
    )


def trim_to_limit(text: str, limit: int = MAX_DESCRIPTION_LENGTH) -> str:
    """Cut at the last sentence (or word) end that fits, never mid-word."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for mark in (". ", "! ", "? "):
        at = cut.rfind(mark)
        if at >= limit // 2:
            return cut[: at + 1]
    return cut.rsplit(" ", 1)[0].rstrip(",;:- ") + "."


def refs_from(rows: Sequence) -> list[AssetRef]:
    return [AssetRef(r.id, r.name, r.asset_type, r.description or "") for r in rows]
