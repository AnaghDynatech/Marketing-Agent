"""Prompt design system for the Visual Agent: a deterministic, versioned prompt builder that turns a post's
Content Agent `graphic` into an image-model prompt in the company's visual style.

See backend/docs/prompt-system.md (how it works, how to add a layout, model or platform) and
backend/analysis/brand-and-layout-findings.md (the rules and their evidence).
"""
from .adapters import available_models, get_adapter
from .builder import BUILDER_VERSION, build_carousel, build_prompt, canonical_json, rebuild
from .edit import apply_edit
from .errors import PromptSystemError
from .loader import LAYOUTS, load_brand, load_layout, load_rules

__all__ = [
    "BUILDER_VERSION", "LAYOUTS", "PromptSystemError", "apply_edit", "available_models", "build_carousel",
    "build_prompt", "canonical_json", "get_adapter", "load_brand", "load_layout", "load_rules", "rebuild",
]
