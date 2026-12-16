"""Adapter registry. Every module in this folder (except base) that defines `ADAPTER` is registered by name, so
adding a model (e.g. FLUX.2) is one new file here - nothing else changes. See docs/prompt-system.md.
"""
from __future__ import annotations

import importlib
import pkgutil

from ..errors import PromptSystemError
from .base import ModelAdapter

_REGISTRY: dict[str, ModelAdapter] | None = None


def _registry() -> dict[str, ModelAdapter]:
    global _REGISTRY
    if _REGISTRY is None:
        found: dict[str, ModelAdapter] = {}
        for info in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
            if info.name == "base":
                continue
            adapter = getattr(importlib.import_module(f"{__name__}.{info.name}"), "ADAPTER", None)
            if isinstance(adapter, ModelAdapter):
                found[adapter.name.lower()] = adapter
        _REGISTRY = found
    return _REGISTRY


def available_models() -> list[str]:
    return sorted(a.name for a in _registry().values())


def get_adapter(name: str) -> ModelAdapter:
    adapter = _registry().get((name or "").strip().lower())
    if adapter is None:
        raise PromptSystemError(f"unknown image model {name!r}; available: {', '.join(available_models())}")
    return adapter
