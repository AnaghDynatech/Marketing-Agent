"""Print the spec and prompt for a graphic WITHOUT calling any model (no network, no credentials).

    cd backend
    python -m visual_agent.prompt_system.render_prompt event_or_webinar visual_agent/prompt_system/samples/event_or_webinar.json --model gpt-image-2 \
        --speaker "Krunal Patel=../Brand Asset/Directors and Employees photos/Krunal Patel Black BG.jpg"

layout: one of the six prompt-system layouts, or "carousel" for every slide (cover, content slides, closing).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):  # run as a file: make `visual_agent` importable from backend/
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "visual_agent.prompt_system"

from visual_agent.prompt_system import LAYOUTS, PromptSystemError, available_models, build_carousel, build_prompt  # noqa: E402

DEFAULT_LOGO = "data/assets/3275e7e04d3a4235a1cde33dab547311_DT_with_Microsoft_logo.png"


def _references(logo: str, speakers: list[str]) -> list[dict]:
    refs = [{"role": "logo_lockup", "path": logo}]
    for item in speakers:
        name, sep, path = item.partition("=")
        if not sep or not name.strip() or not path.strip():
            raise PromptSystemError(f"--speaker must look like 'Full Name=path/to/photo.jpg', got {item!r}")
        refs.append({"role": "speaker_photo", "name": name.strip(), "path": path.strip()})
    return refs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render an image prompt from a Content Agent graphic (no model call).")
    parser.add_argument("layout", choices=[*LAYOUTS, "carousel"])
    parser.add_argument("graphic", help="path to a graphic.json (the Content Agent's graphic object)")
    parser.add_argument("--model", default="gpt-image-2", help=f"one of: {', '.join(available_models())}")
    parser.add_argument("--logo", default=DEFAULT_LOGO, help="logo lockup file (path as it should appear in the spec)")
    parser.add_argument("--speaker", action="append", default=[], help="'Full Name=photo path' (event layout only)")
    parser.add_argument("--art", default=None, help="art brief scene (normally written by the art-direction LLM)")
    parser.add_argument("--slide", type=int, default=None, help="slide number for carousel_content")
    parser.add_argument("--json", action="store_true", help="print the whole result as one JSON object")
    args = parser.parse_args(argv)
    try:
        graphic = json.loads(Path(args.graphic).read_text(encoding="utf-8"))
        refs = _references(args.logo, args.speaker)
        overrides = {"slide_index": args.slide} if args.slide else None
        if args.layout == "carousel":
            results = build_carousel(graphic, art_brief=args.art, model=args.model, references=refs)["slides"]
        else:
            results = [build_prompt(graphic, args.layout, art_brief=args.art, model=args.model, references=refs,
                                    overrides=overrides)]
    except (OSError, ValueError) as exc:  # PromptSystemError is a ValueError
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps([{k: v for k, v in r.items() if k != "spec_json"} for r in results], indent=2, ensure_ascii=False))
        return 0
    for r in results:
        print("=" * 30, r["spec"]["inputs"]["layout"], "|", r["spec"]["inputs"]["model"], "|", r["size"], "=" * 30)
        print("SPEC:")
        print(json.dumps(r["spec"], indent=2, ensure_ascii=False, sort_keys=True))
        print("\nPROMPT:")
        print(r["prompt_text"])
        print("\nNEGATIVE PROMPT:", r["negative_prompt"])
        print("REFERENCE FILES:", r["reference_files"])
        print("ALT TEXT:", r["alt_text"])
        if r["warnings"]:
            print("WARNINGS:", *r["warnings"], sep="\n- ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
