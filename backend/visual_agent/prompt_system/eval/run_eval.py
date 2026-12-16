"""Evaluate the prompt system on the eval set (eval_set.json).

Default: renders every prompt (no network, no cost), scores each one on the automated prompt checks, writes
outputs to backend/eval_output/prompt_system/<item>/<model>/ and prints a table.

    cd backend
    python -m visual_agent.prompt_system.eval.run_eval                 # render + score prompts (free)
    python -m visual_agent.prompt_system.eval.run_eval --check-lock    # regression check only
    python -m visual_agent.prompt_system.eval.run_eval --update-lock   # after a version bump and a clean eval
    python -m visual_agent.prompt_system.eval.run_eval --generate --model gpt-image-2            # prints the call count, stops
    python -m visual_agent.prompt_system.eval.run_eval --generate --model gpt-image-2 --yes      # paid image calls

--generate needs the flag, the model's credentials in the environment, and --yes after the printed estimate.
It reuses an image already generated for the same prompt (same cache key), so a re-run never pays twice.
Image scores are given by a person with the rubric (review.csv next to the outputs); --score totals them.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
from pathlib import Path

from visual_agent.prompt_system import BUILDER_VERSION, build_carousel, build_prompt, get_adapter, load_layout
from visual_agent.prompt_system.art_direction import ART_CONSTRAINTS
from visual_agent.prompt_system.checks import run_checks
from visual_agent.prompt_system.loader import LAYOUTS, PACKAGE_DIR, load_brand, load_rules

EVAL_DIR = Path(__file__).resolve().parent
BACKEND_DIR = PACKAGE_DIR.parents[1]
OUT_DIR = BACKEND_DIR / "test_results" / "prompt_system_eval"  # gitignored runtime output
LOCK_PATH = PACKAGE_DIR / "versions.lock.json"
BUILDER_FILES = ("builder.py", "slots.py", "art_direction.py", "dates.py", "loader.py", "edit.py")
CRITERIA = ("exact_text", "logo", "layout_match", "palette", "typography", "motifs", "imagery",
            "mobile_readability", "defects_absent")
CREDENTIALS = {"gpt-image-2": ("AZURE_OPENAI_IMAGE_ENDPOINT", "AZURE_OPENAI_IMAGE_API_KEY", "AZURE_OPENAI_IMAGE_DEPLOYMENT"),
               "MAI-Image-2.6": ("AZURE_MAI_IMAGE_ENDPOINT", "AZURE_MAI_IMAGE_API_KEY", "AZURE_MAI_IMAGE_DEPLOYMENT")}


# ---------- versions lock (regression check) ----------

def _hash(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.read_text(encoding="utf-8").replace("\r\n", "\n").encode("utf-8"))
    return digest.hexdigest()


def current_components() -> dict:
    """Every versioned part: its declared version and a hash of its content."""
    parts = {"brand.json": (load_brand()["version"], [PACKAGE_DIR / "brand.json"]),
             "rules.json": (load_rules()["version"], [PACKAGE_DIR / "rules.json"])}
    for name in LAYOUTS:
        parts[f"layouts/{name}.json"] = (load_layout(name)["version"], [PACKAGE_DIR / "layouts" / f"{name}.json"])
    for path in sorted((PACKAGE_DIR / "adapters").glob("*.py")):
        if path.stem in ("__init__", "base"):
            continue
        module = __import__(f"visual_agent.prompt_system.adapters.{path.stem}", fromlist=["ADAPTER"])
        parts[f"adapters/{path.name}"] = (module.ADAPTER.version, [path])
    parts["builder"] = (BUILDER_VERSION, [PACKAGE_DIR / f for f in BUILDER_FILES])
    return {name: {"version": version, "sha256": _hash(files)} for name, (version, files) in parts.items()}


def check_lock() -> list[str]:
    """Problems that block a release: content changed without a version bump, or a bump without a new eval."""
    if not LOCK_PATH.exists():
        return ["versions.lock.json is missing: run the eval and --update-lock"]
    locked = json.loads(LOCK_PATH.read_text(encoding="utf-8"))["components"]
    problems = []
    for name, now in current_components().items():
        old = locked.get(name)
        if old is None:
            problems.append(f"{name} is new: run the eval, then --update-lock")
        elif now["version"] == old["version"] and now["sha256"] != old["sha256"]:
            problems.append(f"{name} changed but its version is still {now['version']}: bump the version, re-run the eval, then --update-lock")
        elif now["version"] != old["version"]:
            problems.append(f"{name} is now version {now['version']} (lock has {old['version']}): re-run the eval, then --update-lock")
    problems += [f"{name} was removed: run --update-lock" for name in locked if name not in current_components()]
    return problems


# ---------- automated prompt checks (proxy for the rubric, before any image exists) ----------

def prompt_scores(result: dict, layout_name: str) -> dict:
    prompt, spec, rules = result["prompt_text"], result["spec"], load_rules()
    layout, brand = load_layout(layout_name), load_brand()
    texts = []
    for item in spec["text_items"]:
        texts += [f"\"{line['text']}\"" for line in item["lines"]] if "lines" in item else []
        if "parts" in item:
            texts += [f"\"{item['parts']['name']}\""] + ([f"\"{item['parts']['title']}\""] if item["parts"]["title"] else [])
        elif "lines" not in item:
            texts.append(f"\"{item['text']}\"")
    found = sum(t in prompt for t in texts)
    zones = [z["zone"] for z in spec["zones"]]
    score = lambda ok, partial=False: 2 if ok else (1 if partial else 0)  # noqa: E731
    first_ref = spec["reference_files"][0] if spec["reference_files"] else {}
    width, height = (int(x) for x in result["size"].split("x"))
    return {
        "exact_text": score(found == len(texts), found > 0),
        "logo": score(first_ref.get("role") == "logo_lockup" and "Use the attached logo lockup file exactly" in prompt),
        "layout_match": score(all(f"- {z.replace('_', ' ')}: x " in prompt for z in zones)),
        "palette": score(all(brand["palette"][k]["hex"] in prompt for k in ("indigo", "curious_blue")) and "never the dominant colour" in prompt),
        "typography": score(brand["typography"]["family"] in prompt and "condensed" in prompt),
        "motifs": score(all(f"- {d.replace('_', ' ')}: x " in prompt for d in layout["decor"])),
        "imagery": score(ART_CONSTRAINTS in prompt if "hero" in layout["zones"] else True),
        "mobile_readability": score("safe area" in prompt and "No text smaller than" in prompt and width * height > 0),
        "defects_absent": score(all(n in prompt for n in rules["negative"])),
    }


# ---------- eval run ----------

def _builds(item: dict, model: str) -> list[tuple[str, dict]]:
    graphic = json.loads((PACKAGE_DIR / item["graphic"]).read_text(encoding="utf-8"))
    refs = [{"role": "logo_lockup", "path": EVAL_SET["logo"]}]
    refs += [{"role": "speaker_photo", "name": s["name"], "path": s["path"]} for s in item["speakers"]]
    if item["layout"] == "carousel":
        result = build_carousel(graphic, art_brief=item["art_brief"], model=model, references=refs)
        return list(zip(result["order"], result["slides"]))
    return [(item["layout"], build_prompt(graphic, item["layout"], art_brief=item["art_brief"], model=model, references=refs))]


def _has_credentials(model: str) -> bool:
    return all(os.getenv(name) for name in CREDENTIALS.get(model, ("missing",)))


def run(models: list[str], generate: bool, yes: bool) -> int:
    rows, failures, planned = [], 0, []
    for item in EVAL_SET["items"]:
        for model in models:
            for slide_name, result in _builds(item, model):
                layout_name = slide_name.split(":")[0]
                scores = prompt_scores(result, layout_name)
                total = sum(scores.values())
                failures += total < 2 * len(CRITERIA)
                out = OUT_DIR / item["id"] / model / slide_name.replace(":", "_")
                out.mkdir(parents=True, exist_ok=True)
                (out / "spec.json").write_text(json.dumps(result["spec"], indent=1, ensure_ascii=False, sort_keys=True), encoding="utf-8")
                (out / "prompt.txt").write_text(result["prompt_text"], encoding="utf-8")
                rows.append((item["id"], model, slide_name, total, result["size"], len(result["warnings"])))
                if generate and not (out / f"{result['cache_key'][:16]}.png").exists():
                    planned.append((out, result, model))
    print(f"{'item':<18} {'model':<14} {'slide':<20} {'prompt score':<12} {'size':<10} warnings")
    for row in rows:
        print(f"{row[0]:<18} {row[1]:<14} {row[2]:<20} {row[3]:>2}/{2 * len(CRITERIA):<9} {row[4]:<10} {row[5]}")
    print(f"\nprompts rendered: {len(rows)}; below 18/18: {failures}; outputs in {OUT_DIR}")
    if not generate:
        return 1 if failures else 0
    print(f"\nESTIMATED PAID CALLS: {len(planned)} image calls ({', '.join(models)}), 0 LLM calls (the eval uses fixed art briefs). "
          "Images already generated for the same prompt are reused.")
    import visual_agent.config  # noqa: F401 - loads backend/.env (values are only checked for presence, never printed)

    missing = [m for m in models if not _has_credentials(m)]
    if missing:
        print(f"not generating: credentials missing for {', '.join(missing)} (see backend/.env.example)")
        return 2
    if not yes:
        print("not generating: add --yes to make these calls")
        return 0
    from visual_agent.prompt_system.adapters.base import SizeChoice

    for out, result, model in planned:
        canvas = result["spec"]["canvas"]
        size = SizeChoice(canvas["width"], canvas["height"], False, canvas["size_note"])
        files = [BACKEND_DIR / p for p in result["reference_files"]]
        image = get_adapter(model).generate(result["prompt_text"], size, files)
        (out / f"{result['cache_key'][:16]}.png").write_bytes(image)
        checks = run_checks(image, result, BACKEND_DIR / EVAL_SET["logo"])
        (out / "checks.json").write_text(json.dumps(checks, indent=1), encoding="utf-8")
        review = out / "review.csv"
        if not review.exists():
            with review.open("w", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerow(["criterion", "score_0_to_2", "note"])
                csv.writer(fh).writerows([[c, "", ""] for c in CRITERIA])
        print("generated", out)
    return 0


def score_reviews() -> int:
    """Totals the filled-in review.csv files against the per-layout image thresholds."""
    thresholds = EVAL_SET["thresholds"]["image"]
    layouts = {i["id"]: i["layout"] for i in EVAL_SET["items"]}
    bad = 0
    for review in sorted(OUT_DIR.glob("*/*/*/review.csv")):
        item = review.parts[-4]
        scores = {r["criterion"]: r["score_0_to_2"] for r in csv.DictReader(review.open(encoding="utf-8"))}
        if any(v == "" for v in scores.values()):
            print(f"{review.parent}: not scored yet")
            continue
        values = {k: int(v) for k, v in scores.items()}
        rule = thresholds[layouts[item]]
        ok = (sum(values.values()) >= rule["min_total"] and all(values[c] == 2 for c in rule["must_score_2"])
              and (not rule["no_zero"] or 0 not in values.values()))
        bad += not ok
        print(f"{review.parent}: {sum(values.values())}/18 {'PASS' if ok else 'FAIL'}")
    return 1 if bad else 0


EVAL_SET = json.loads((EVAL_DIR / "eval_set.json").read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--model", action="append", help="limit to one or more models (default: all in eval_set.json)")
    parser.add_argument("--generate", action="store_true", help="also generate images (paid; needs credentials and --yes)")
    parser.add_argument("--yes", action="store_true", help="confirm the paid calls printed by --generate")
    parser.add_argument("--check-lock", action="store_true", help="only run the version regression check")
    parser.add_argument("--update-lock", action="store_true", help="write versions.lock.json after a clean prompt eval")
    parser.add_argument("--score", action="store_true", help="total the filled-in review.csv files")
    args = parser.parse_args(argv)
    if args.check_lock:
        problems = check_lock()
        print("\n".join(problems) or "versions lock OK")
        return 1 if problems else 0
    if args.score:
        return score_reviews()
    code = run(args.model or EVAL_SET["models"], args.generate, args.yes)
    if args.update_lock:
        if code != 0:
            print("lock NOT updated: the prompt eval is not clean")
            return code
        LOCK_PATH.write_text(json.dumps({"components": current_components(), "eval": "prompt checks 18/18 on every item and model"},
                                        indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"lock updated: {LOCK_PATH.name}")
    return code


if __name__ == "__main__":
    sys.exit(main())
