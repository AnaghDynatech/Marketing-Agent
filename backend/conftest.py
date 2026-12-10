"""Test-wide settings, loaded by pytest before any test module.

Tests never send traces to LangSmith, even when backend/.env switches tracing on: LANGSMITH_TRACING is set to false
here, before any module loads .env (load_dotenv never overrides a variable that is already set). Tests that check
the tracing code switch it on themselves, with LangSmith replaced by a fake.
"""
import os

os.environ["LANGSMITH_TRACING"] = "false"
