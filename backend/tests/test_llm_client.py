"""Verifies the grounding guarantee: every returned topic's source_link must be
one of the real candidate URLs we fetched, never something the model invented.
The model only names item ids; the topic writer (research_agent/improved.py)
resolves them back to the fetched articles through the shared client."""
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from research_agent import improved
from research_agent.config import AzureOpenAIConfig
from research_agent.llm_client import ResearchLLM
from research_agent.models import Candidate

_CONFIG = AzureOpenAIConfig(
    endpoint="https://fake.services.ai.azure.com/openai/v1",
    api_key="fake-key",
    deployment="fake-deployment",
    fallback_deployment=None,
    reasoning_effort="low",
)

_CANDIDATES = [
    Candidate(
        title="Dynamics 365 Copilot for Sales ships new features",
        url="https://www.microsoft.com/post-0",
        source_type="blog",
        source_category="Sales",
        origin_url="https://www.microsoft.com",
        published_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
        summary="New AI features for sellers.",
    ),
    Candidate(
        title="Azure Fabric November release notes",
        url="https://www.microsoft.com/post-1",
        source_type="blog",
        source_category="Fabric",
        origin_url="https://www.microsoft.com",
        published_at=datetime(2026, 11, 18, tzinfo=timezone.utc),
        summary="Monthly release notes.",
    ),
]


def _topic(item_id: int, name: str, score: int) -> dict:
    return {
        "item_ids": [item_id],
        "primary_item_id": item_id,
        "topic_name": name,
        "caption": "A caption that fits. It says why.",
        "short_brief": "Why a company audience would care.",
        "score": score,
        "pillar": "Business Applications" if item_id == 0 else "Data & BI",
        "borderline": False,
        "borderline_reason": None,
        "repeat_of": None,
        "history_note": "Nothing similar in the history.",
        "citations": [{"sentence": s, "support": []}
                      for s in ("A caption that fits.", "It says why.", "Why a company audience would care.")],
    }


def _fake_response(topics: list[dict]):
    function_call_item = SimpleNamespace(
        type="function_call",
        name="submit_topics",
        arguments=json.dumps({"topics": topics}),
    )
    return SimpleNamespace(output=[function_call_item])


def test_valid_item_id_is_grounded_to_real_url():
    with patch("research_agent.llm_client.OpenAI") as MockClient:
        MockClient.return_value.responses.create.return_value = _fake_response(
            [_topic(0, "Copilot for Sales momentum", 88)]
        )
        results = improved.rank_topics(ResearchLLM(_CONFIG), "IT", _CANDIDATES, 10)

    assert len(results) == 1
    assert results[0]["source_link"] == _CANDIDATES[0].url
    assert results[0]["source_type"] == "blog"
    assert results[0]["topic_name"] == "Copilot for Sales momentum"


def test_out_of_range_item_id_is_dropped():
    answer = [_topic(99, "Hallucinated topic", 50), _topic(1, "Fabric release notes", 70)]
    with patch("research_agent.llm_client.OpenAI") as MockClient:
        MockClient.return_value.responses.create.return_value = _fake_response(answer)
        results = improved.rank_topics(ResearchLLM(_CONFIG), "IT", _CANDIDATES, 10)

    assert len(results) == 1
    assert results[0]["source_link"] == _CANDIDATES[1].url


def test_empty_candidates_short_circuits_without_calling_llm():
    with patch("research_agent.llm_client.OpenAI") as MockClient:
        results = improved.rank_topics(ResearchLLM(_CONFIG), "IT", [], 10)
    MockClient.return_value.responses.create.assert_not_called()
    assert results == []
