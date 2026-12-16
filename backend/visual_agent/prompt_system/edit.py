"""Edit flow: apply a patch to a stored spec and build the prompt again.

A patch is a flat object of dotted paths into the spec's inputs, e.g.
    {"art_brief.scene": "a warehouse at dusk", "graphic.boxes.1.title": "Faster close"}
Only the listed paths change; everything else - the logo, speaker photos, model, layout and platform - stays
exactly as it was, so a regeneration keeps the same files and text. A path outside EDITABLE is refused.
"""
from __future__ import annotations

import copy
import json

from .builder import build_prompt, canonical_json, sha256
from .errors import PromptSystemError

EDITABLE = (
    "art_brief.scene", "art_brief.style", "art_brief.avoid",
    "overrides.headline_lines",
    "graphic.headline", "graphic.subheadline", "graphic.bottom_line", "graphic.cta_line",
    "graphic.boxes", "graphic.sections", "graphic.details", "graphic.slides",
)


def _allowed(path: str) -> bool:
    return any(path == p or path.startswith(p + ".") for p in EDITABLE)


def _set(root: dict, path: str, value) -> None:
    parts = path.split(".")
    node = root
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        if isinstance(node, list):
            if not part.isdigit() or int(part) >= len(node):
                raise PromptSystemError(f"edit path {path!r}: no item {part} in that list")
            key = int(part)
        else:
            key = part
            if not last and key not in node:
                node[key] = {}
        if last:
            node[key] = value
        else:
            node = node[key]


def apply_edit(spec: dict | str, edit_patch: dict) -> dict:
    """Returns a full build result for the edited spec; spec.lineage names the parent spec and the edited paths."""
    spec = json.loads(spec) if isinstance(spec, str) else copy.deepcopy(spec)
    if not isinstance(edit_patch, dict):
        raise PromptSystemError("edit_patch must be an object of dotted paths to new values")
    refused = sorted(p for p in edit_patch if not _allowed(p))
    if refused:
        raise PromptSystemError(f"these fields cannot be edited: {', '.join(refused)} "
                                f"(editable: {', '.join(EDITABLE)})")
    inputs = copy.deepcopy(spec["inputs"])
    for path in sorted(edit_patch):
        _set(inputs, path, copy.deepcopy(edit_patch[path]))
    result = build_prompt(inputs["graphic"], inputs["layout"], None, inputs["art_brief"], inputs["model"],
                          inputs["references"], inputs["overrides"])
    if result["versions"] != spec.get("versions"):
        result["warnings"].append(f"prompt system versions changed since the base spec: {spec.get('versions')} -> "
                                  f"{result['versions']}")
    result["spec"]["lineage"] = {"parent_spec_sha256": sha256(canonical_json(spec)), "edited_fields": sorted(edit_patch)}
    result["spec"]["warnings"] = result["warnings"]
    result["spec_json"] = canonical_json(result["spec"])
    return result
