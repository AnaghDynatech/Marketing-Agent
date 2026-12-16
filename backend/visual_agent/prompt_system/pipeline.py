"""Runtime path of the prompt system, behind a feature switch that is OFF by default.

    VISUAL_PROMPT_SYSTEM=on                  turn the new path on (anything else = classic Visual Agent)
    VISUAL_PROMPT_SYSTEM_MODEL=gpt-image-2   which adapter to use (gpt-image-2 or MAI-Image-2.6)

One post image = one art-brief LLM call + one image call (the same count as the classic path). No retries:
a failed check is a warning stored with the spec, and a person decides whether to regenerate.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .adapters import get_adapter
from .adapters.base import SizeChoice
from .art_direction import ArtDirectionLLM
from .builder import DEFAULT_MODEL, build_prompt
from .checks import run_checks, warnings_from
from .edit import apply_edit
from .loader import load_brand, load_layout

SWITCH_ENV = "VISUAL_PROMPT_SYSTEM"
MODEL_ENV = "VISUAL_PROMPT_SYSTEM_MODEL"
SUPPORTED_PLATFORMS = ("linkedin",)
# Content Agent layout -> prompt-system layout. A carousel post gets its cover image: the app stores one image
# per version; build_carousel renders every slide's prompt when multi-image versions exist.
RUNTIME_LAYOUTS = {"headline_boxes": "headline_boxes", "one_pager": "one_pager",
                   "event_or_webinar": "event_or_webinar", "carousel": "carousel_cover"}
PHOTO_EXTENSIONS = {".png", ".jpg", ".jpeg"}
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'.-]*")


def is_enabled() -> bool:
    return (os.getenv(SWITCH_ENV) or "").strip().lower() in {"1", "on", "true", "yes"}


def selected_model() -> str:
    return (os.getenv(MODEL_ENV) or "").strip() or DEFAULT_MODEL


def applies(platform_name: str | None, content_layout: str | None, graphic: dict | None) -> bool:
    return (is_enabled() and bool(graphic) and (platform_name or "").strip().lower() in SUPPORTED_PLATFORMS
            and content_layout in RUNTIME_LAYOUTS)


def _person_name_in(asset_name: str, lines: list[str]) -> str | None:
    """The longest run (2+ words) of the asset's name that a detail line contains, as written in that line."""
    words = _WORD_RE.findall(asset_name or "")
    for size in range(len(words), 1, -1):
        for start in range(len(words) - size + 1):
            run = " ".join(words[start:start + size])
            for line in lines:
                at = line.lower().find(run.lower())
                if at >= 0:
                    return line[at:at + len(run)]
    return None


def speaker_references(person_assets: list[dict], graphic: dict, content_layout: str, resolve: Callable[[str], Path],
                       warnings: list[str]) -> list[dict]:
    """Speaker photos for an event post: a person asset whose name a detail line contains. First asset wins per
    person (assets come in id order). Never more than the layout shows; the rest stay as text, with a warning."""
    if RUNTIME_LAYOUTS.get(content_layout) != "event_or_webinar":
        return []
    lines = [str(d).strip() for d in graphic.get("details") or [] if str(d).strip()]
    limit = next(s["max_speakers"] for s in load_layout("event_or_webinar")["slots"] if s["kind"] == "event_details")
    refs, seen = [], set()
    for asset in person_assets:
        path = resolve(asset["file_link"])
        if asset.get("asset_type") != "person" or path.suffix.lower() not in PHOTO_EXTENSIONS:
            continue
        name = _person_name_in(asset.get("name") or "", lines)
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        if len(refs) == limit:
            warnings.append(f"speaker photo for {name} not attached: the layout shows at most {limit}; the name stays as text")
            continue
        refs.append({"role": "speaker_photo", "path": str(path), "name": name})
    return refs


@dataclass
class Outcome:
    image_bytes: bytes
    build: dict
    record: dict


def generate(*, graphic: dict, content_layout: str, platform_name: str, industry_name: str, topic_name: str,
             visual_direction: dict | None, logo_path: Path, speakers: list[dict], base_dir: Path,
             edit_request: str | None = None, previous_spec: dict | None = None, art_llm=None) -> Outcome:
    """Art brief (LLM) -> deterministic prompt -> one image call -> checks. Raises PromptSystemError for bad
    content, ArtDirectionError / ImageModelError for service failures. Reference paths are stored relative to
    base_dir (the backend folder), so a spec never carries a machine-specific path."""
    from visual_agent.config import load_image_prompt_config
    from content_agent.llm_client import graphic_text

    model = get_adapter(selected_model()).name
    brand = load_brand()
    llm = art_llm or ArtDirectionLLM(load_image_prompt_config().azure)
    previous_scene = ((previous_spec or {}).get("inputs") or {}).get("art_brief", {}).get("scene")
    art = llm.write_brief(display_name=brand["display_name"], topic_name=topic_name, industry=industry_name,
                          graphic_text=graphic_text(graphic), visual_direction=visual_direction,
                          edit_request=edit_request if previous_spec else None, previous_scene=previous_scene)
    if previous_spec and edit_request:
        build = apply_edit(previous_spec, {"art_brief.scene": art["scene"], "art_brief.style": art["style"]})
    else:
        references = [{"role": "logo_lockup", "path": spec_path(logo_path, base_dir)}]
        references += [{**s, "path": spec_path(Path(s["path"]), base_dir)} for s in speakers]
        build = build_prompt(graphic, RUNTIME_LAYOUTS[content_layout], art_brief=art, model=model,
                             references=references, overrides={"platform": platform_name.strip().lower()})
    canvas = build["spec"]["canvas"]
    size = SizeChoice(canvas["width"], canvas["height"], canvas["width"] != canvas["layout_width"], canvas["size_note"])
    files = [Path(p) if Path(p).is_absolute() else base_dir / p for p in build["reference_files"]]
    image = get_adapter(build["spec"]["inputs"]["model"]).generate(build["prompt_text"], size, files)
    checks = run_checks(image, build, logo_path)
    record = {"spec": build["spec"], "versions": build["versions"], "cache_key": build["cache_key"],
              "alt_text": build["alt_text"], "checks": checks, "warnings": build["warnings"] + warnings_from(checks)}
    return Outcome(image, build, record)


def spec_path(path: Path, base_dir: Path) -> str:
    try:
        return Path(path).resolve().relative_to(Path(base_dir).resolve()).as_posix()
    except ValueError:
        return Path(path).as_posix()


def spec_sidecar(image_path: Path) -> Path:
    return image_path.with_suffix(".prompt.json")


def save_spec(image_path: Path, record: dict) -> None:
    spec_sidecar(image_path).write_text(json.dumps(record, sort_keys=True, ensure_ascii=False, indent=1), encoding="utf-8")


def load_spec(image_path: Path) -> dict | None:
    path = spec_sidecar(image_path)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
