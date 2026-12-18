"""Test-wide settings, loaded by pytest before any test module.

Tests never send traces to LangSmith, even when backend/.env switches tracing on: LANGSMITH_TRACING is set to false
here, before any module loads .env (load_dotenv never overrides a variable that is already set). Tests that check
the tracing code switch it on themselves, with LangSmith replaced by a fake.

Tests never turn a video's sound into text with the real speech-to-text deployment either: an empty
AZURE_OPENAI_TRANSCRIBE_DEPLOYMENT switches that fallback off (video_agent/speech.py reads the environment first).
Tests of it set their own settings, with yt-dlp and the model replaced by fakes.
"""
import os

os.environ["LANGSMITH_TRACING"] = "false"
os.environ["AZURE_OPENAI_TRANSCRIBE_DEPLOYMENT"] = ""
