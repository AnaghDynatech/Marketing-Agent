"""Verifies the grounding guarantee: every returned topic's source_link must be
one of the real candidate URLs we fetched, never something the model invented."""
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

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
        url="https://example.com/post-0",
        source_type="blog",
        source_category="Sales",
        origin_url="https://example.com",
        published_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
        summary="New AI features for sellers.",
    ),
    Candidate(
        title="Azure Fabric November release notes",
        url="https://example.com/post-1",
        source_type="blog",
        source_category="Fabric",
        origin_url="https://example.com",
        published_at=datetime(2026, 11, 18, tzinfo=timezone.utc),
        summary="Monthly release notes.",
    ),
]


def _fake_response(tool_arguments: dict):
    function_call_item = SimpleNamespace(
        type="function_call",
        name="submit_topics",
        arguments=json.dumps(tool_arguments),
    )
    return SimpleNamespace(output=[function_call_item])


def test_valid_item_id_is_grounded_to_real_url():
    payload = {
        "topics": [
            {
                "item_id": 0,
                "topic_name": "Copilot for Sales momentum",
                "caption": "Dynamics 365 Copilot for Sales just shipped new AI features for sellers.",
                "short_brief": "Highlights the newest Copilot for Sales capabilities.",
                "score": 88,
            }
        ]
    }
    with patch("research_agent.llm_client.OpenAI") as MockClient:
        MockClient.return_value.responses.create.return_value = _fake_response(payload)
        llm = ResearchLLM(_CONFIG)
        results = llm.rank_topics("IT", _CANDIDATES, topics_per_run=10)

    assert len(results) == 1
    assert results[0]["source_link"] == _CANDIDATES[0].url
    assert results[0]["source_type"] == "blog"
    assert results[0]["topic_name"] == "Copilot for Sales momentum"


def test_out_of_range_item_id_is_dropped():
    payload = {
        "topics": [
            {
                "item_id": 99,
                "topic_name": "Hallucinated topic",
                "caption": "This did not come from any real source.",
                "short_brief": "Should be dropped.",
                "score": 50,
            },
            {
                "item_id": 1,
                "topic_name": "Fabric release notes",
                "caption": "Azure Fabric shipped its November release notes.",
                "short_brief": "Monthly update worth sharing.",
                "score": 70,
            },
        ]
    }
    with patch("research_agent.llm_client.OpenAI") as MockClient:
        MockClient.return_value.responses.create.return_value = _fake_response(payload)
        llm = ResearchLLM(_CONFIG)
        results = llm.rank_topics("IT", _CANDIDATES, topics_per_run=10)

    assert len(results) == 1
    assert results[0]["source_link"] == _CANDIDATES[1].url


def test_empty_candidates_short_circuits_without_calling_llm():
    with patch("research_agent.llm_client.OpenAI") as MockClient:
        llm = ResearchLLM(_CONFIG)
        results = llm.rank_topics("IT", [], topics_per_run=10)
    MockClient.return_value.responses.create.assert_not_called()
    assert results == []
