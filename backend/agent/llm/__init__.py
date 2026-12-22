"""Which model the Assistant talks to (AGENT_PROVIDER in backend/.env); tests set a scripted one with set_provider."""
from __future__ import annotations

import threading

from agent.config import load_config
from agent.llm.base import LLMProvider

_provider: LLMProvider | None = None
_lock = threading.Lock()


def get_provider() -> LLMProvider:
    global _provider
    with _lock:
        if _provider is None:
            config = load_config()
            if config.provider == "fake":
                from agent.llm.fake import FakeProvider

                _provider = FakeProvider()
            else:
                from agent.llm.azure import AzureProvider

                _provider = AzureProvider(config)
        return _provider


def set_provider(provider: LLMProvider | None) -> None:
    """Use this provider from now on (None: build it again from the settings on the next call)."""
    global _provider
    with _lock:
        _provider = provider
