"""Slot mapper: puts the Content Agent's `graphic` text into a layout's slots.

Rules (prompt-system spec):
- text is copied EXACTLY (only outer whitespace is trimmed, as the Content Agent does); nothing is invented;
- an empty optional slot removes its element (its zone is left out of the prompt);
- an empty required slot, or text over a limit, raises PromptSystemError with a clear message - never a silent
  cut. The limits in layouts/*.json equal the Content Agent's own (a unit test keeps them in step).

Line breaks for headlines and the event detail roles are decided by deterministic code, never by a model.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

from .dates import date_warning, is_date_line
from .errors import PromptSystemError

GRAPHIC_FIELDS = ("headline", "subheadline", "boxes", "bottom_line", "slides", "sections", "details", "cta_line", "contact")
_SEPARATORS = " ,|-–—:"


def clean(value) -> str:
    return str(value).strip() if value is not None else ""


def word_count(text: str) -> int:
    return len(text.split())


@dataclass
class Mapped:
    items: list[dict] = field(default_factory=list)  # one dict per text element, exact text in "text"
    omitted: list[str] = field(default_factory=list)  # zones removed because their optional slot was empty
    warnings: list[str] = field(default_factory=list)
    speakers: list[dict] = field(default_factory=list)  # speaker photo references actually used, in order


def split_lines(text: str, n: int) -> list[str]:
    """Splits text at word boundaries into n lines, as even in length as possible (deterministic)."""
    words = text.split()
    n = max(1, min(n, len(words)))

    def length(i: int, j: int) -> int:
        return len(" ".join(words[i:j]))

    @lru_cache(maxsize=None)
    def best(i: int, k: int) -> tuple[int, int, tuple[int, ...]]:
        if k == 1:
            size = length(i, len(words))
            return size, size * size, (len(words),)
        options = []
        for j in range(i + 1, len(words) - k + 2):
            size = length(i, j)
            longest, squares, breaks = best(j, k - 1)
            options.append((max(size, longest), size * size + squares, (j, *breaks)))
        return min(options)

    lines, start = [], 0
    for end in best(0, n)[2]:
        lines.append(" ".join(words[start:end]))
        start = end
    return lines


def _plan_lines(text: str, slot: dict, override: list | None, warnings: list[str]) -> list[dict]:
    lo, hi = slot["lines"]
    if override is not None:
        lines = [clean(x) for x in override]
        if " ".join(" ".join(lines).split()) != " ".join(text.split()):
            raise PromptSystemError(f"headline_lines must join to the exact {slot['name']} text {text!r}")
        if not lo <= len(lines) <= hi:
            raise PromptSystemError(f"headline_lines needs {lo} to {hi} lines for this layout, got {len(lines)}")
    else:
        lines = []
        for n in range(lo, hi + 1):
            lines = split_lines(text, n)
            if max(len(x) for x in lines) <= slot["max_line_chars"]:
                break
        else:
            warnings.append(f"{slot['name']} is long for its zone; the image model may need a smaller type size")
    bold_first = slot.get("emphasis") == "alternate_bold_first"
    return [{"text": line, "emphasis": bold_first and i % 2 == 0} for i, line in enumerate(lines)]


def _limit(text: str, label: str, max_words: int | None, min_words: int | None = None) -> None:
    n = word_count(text)
    if max_words is not None and n > max_words:
        raise PromptSystemError(f"{label} has {n} words; the limit is {max_words} (shorten it in the content, "
                                "the prompt system never cuts text)")
    if min_words is not None and n < min_words:
        raise PromptSystemError(f"{label} has {n} words; it needs at least {min_words}")


def _count(items: list, slot: dict, label: str) -> None:
    lo, hi = slot.get("min_items", 0), slot.get("max_items", len(items))
    if not lo <= len(items) <= hi:
        raise PromptSystemError(f"{label} needs {lo} to {hi} items, got {len(items)}")


def _text_slot(value: str, slot: dict, mapped: Mapped, overrides: dict) -> None:
    if not value:
        if slot["required"]:
            raise PromptSystemError(f"required slot '{slot['name']}' (graphic.{slot['source']}) is empty")
        mapped.omitted.append(slot["zone"])
        return
    _limit(value, slot["name"], slot.get("max_words"), slot.get("min_words"))
    item = {"zone": slot["zone"], "slot": slot["source"], "label": slot["name"], "text": value}
    if "lines" in slot:
        override = overrides.get("headline_lines") if slot["name"] == "headline" else None
        item["lines"] = _plan_lines(value, slot, override, mapped.warnings)
    mapped.items.append(item)


def _boxes_slot(boxes: list, slot: dict, mapped: Mapped) -> None:
    if not boxes and not slot["required"]:
        mapped.omitted.append(slot["zone"])
        return
    _count(boxes, slot, "boxes")
    for i, box in enumerate(boxes):
        title, detail = clean((box or {}).get("title")), clean((box or {}).get("detail"))
        if not title:
            raise PromptSystemError(f"box {i + 1} has no title")
        _limit(title, f"box {i + 1} title", slot["max_title_words"])
        _limit(detail, f"box {i + 1} detail", slot["max_detail_words"])
        mapped.items.append({"zone": slot["zone"], "slot": f"boxes[{i}].title", "label": f"box {i + 1} title", "text": title})
        if detail:
            mapped.items.append({"zone": slot["zone"], "slot": f"boxes[{i}].detail", "label": f"box {i + 1} detail", "text": detail})


def _sections_slot(sections: list, slot: dict, mapped: Mapped) -> None:
    _count(sections, slot, "sections")
    for i, sec in enumerate(sections):
        sec = sec or {}
        title, body = clean(sec.get("title")), clean(sec.get("body"))
        bullets = [clean(b) for b in sec.get("bullets") or [] if clean(b)]
        if not title:
            raise PromptSystemError(f"section {i + 1} has no title")
        if not body and not bullets:
            raise PromptSystemError(f"section {i + 1} has neither a body nor bullets")
        if len(bullets) > slot["max_bullets"]:
            raise PromptSystemError(f"section {i + 1} has {len(bullets)} bullets; the limit is {slot['max_bullets']}")
        mapped.items.append({"zone": slot["zone"], "slot": f"sections[{i}].title", "label": f"section {i + 1} title", "text": title})
        if body:
            mapped.items.append({"zone": slot["zone"], "slot": f"sections[{i}].body", "label": f"section {i + 1} body", "text": body})
        for j, bullet in enumerate(bullets):
            _limit(bullet, f"section {i + 1} bullet {j + 1}", slot["max_bullet_words"])
            mapped.items.append({"zone": slot["zone"], "slot": f"sections[{i}].bullets[{j}]",
                                 "label": f"section {i + 1} bullet {j + 1}", "text": bullet})


def _speaker_parts(line: str, name: str) -> dict | None:
    """Name and job title as exact substrings of the line, when the line starts with the person's name."""
    if not line.lower().startswith(name.lower()):
        return None
    title = line[len(name):].lstrip(_SEPARATORS).strip()
    return {"name": line[:len(name)], "title": title}


def _details_slot(details: list, slot: dict, mapped: Mapped, speaker_refs: list[dict]) -> None:
    lines = [clean(d) for d in details if clean(d)]
    _count(lines, slot, "details")
    if len(speaker_refs) > slot["max_speakers"]:
        raise PromptSystemError(f"this layout shows at most {slot['max_speakers']} speaker photos; "
                                f"{len(speaker_refs)} were supplied")
    zones, used = slot["zones"], set()
    for i, line in enumerate(lines):
        _limit(line, f"detail line {i + 1}", slot["max_words_each"])
        item = {"slot": f"details[{i}]", "text": line}
        ref = next((r for r in speaker_refs if r["name"].lower() in line.lower() and r["index"] not in used), None)
        if ref is not None:
            used.add(ref["index"])
            item.update(zone=zones["speaker"], label=f"speaker {len(mapped.speakers) + 1}", photo=ref["index"])
            parts = _speaker_parts(line, ref["name"])
            if parts:
                item["parts"] = parts
            mapped.speakers.append(ref)
        elif is_date_line(line):
            item.update(zone=zones["date"], label="date")
            warning = date_warning(line)
            if warning:
                mapped.warnings.append(warning)
        else:
            item.update(zone=zones["facts"], label=f"fact {i + 1}")
        mapped.items.append(item)
    missing = [r["name"] for r in speaker_refs if r["index"] not in used]
    if missing:
        raise PromptSystemError(f"a speaker photo was supplied for {', '.join(missing)} but no detail line names "
                                "them; a face is never shown without the person's name")
    for role in ("speaker", "date", "facts"):
        if not any(it["zone"] == zones[role] for it in mapped.items):
            mapped.omitted.append(zones[role])


def _slide_slot(slides: list, slot: dict, mapped: Mapped, overrides: dict) -> None:
    _count(slides, slot, "slides")
    index = overrides.get("slide_index")
    if not isinstance(index, int) or not 1 <= index <= len(slides):
        raise PromptSystemError(f"carousel_content needs overrides.slide_index between 1 and {len(slides)}")
    slide = slides[index - 1] or {}
    title, body = clean(slide.get("title")), clean(slide.get("body"))
    if not title or not body:
        raise PromptSystemError(f"slide {index} needs a title and a body")
    _limit(title, f"slide {index} title", slot["max_title_words"])
    _limit(body, f"slide {index} body", slot["max_body_words"])
    mapped.items.append({"zone": slot["zones"]["title"], "slot": f"slides[{index - 1}].title", "label": "slide title", "text": title})
    mapped.items.append({"zone": slot["zones"]["body"], "slot": f"slides[{index - 1}].body", "label": "slide body", "text": body})


def map_slots(graphic: dict, layout: dict, speaker_refs: list[dict], overrides: dict) -> Mapped:
    if not isinstance(graphic, dict):
        raise PromptSystemError("graphic must be the Content Agent's graphic object (a JSON object)")
    mapped = Mapped()
    used_sources = set()
    for slot in layout["slots"]:
        kind, source = slot["kind"], slot["source"]
        used_sources.add(source)
        if kind == "text":
            _text_slot(clean(graphic.get(source)), slot, mapped, overrides)
        elif kind == "boxes":
            _boxes_slot(list(graphic.get(source) or []), slot, mapped)
        elif kind == "sections":
            _sections_slot(list(graphic.get(source) or []), slot, mapped)
        elif kind == "event_details":
            _details_slot(list(graphic.get(source) or []), slot, mapped, speaker_refs)
        elif kind == "slide":
            _slide_slot(list(graphic.get(source) or []), slot, mapped, overrides)
        else:
            raise PromptSystemError(f"layout {layout['layout']} has an unknown slot kind {kind!r}")
    if speaker_refs and not any(s["kind"] == "event_details" for s in layout["slots"]):
        raise PromptSystemError(f"speaker photos are only used by the event_or_webinar layout, not {layout['layout']}")
    total_max = layout.get("total_max_words")
    if total_max:
        total = sum(word_count(it["text"]) for it in mapped.items if it["slot"] != "contact")
        if total > total_max:
            raise PromptSystemError(f"the graphic has {total} words; the {layout['layout']} limit is {total_max}")
    for name in GRAPHIC_FIELDS:
        if name not in used_sources and graphic.get(name) and layout["style_group"] != "carousel":
            mapped.warnings.append(f"graphic.{name} is not used by the {layout['layout']} layout")
    return mapped
