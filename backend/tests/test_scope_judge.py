"""The scope (scope_judge/scope.py) and the LLM judge (scope_judge/judge.py).

Mocks only: the model is replaced in memory. No database or network is used.
"""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import openai
import pytest

from research_agent.config import AzureOpenAIConfig
from research_agent.llm_client import LLMRankingError, ResearchLLM
from scope_judge import judge as j
from scope_judge.scope import (
    ALL_PRODUCTS,
    EXCLUSIONS,
    HARDWARE,
    KEPT_VIDEO_KINDS,
    MARKETPLACE,
    NOT_SOLD,
    PILLARS,
    VIDEO_KINDS,
    excluded_area,
    pillars_text,
)

AZURE = AzureOpenAIConfig("https://fake.example/openai/v1", "fake", "fake-deployment", None, "low")
DOWN = openai.APIConnectionError(request=httpx.Request("POST", "https://fake.example"))  # the model can't be reached


def verdict(i, in_scope=True, pillar="Data & BI", area="none", reason="Fabric is in scope.", products=("Fabric",),
            kind="product update"):
    out = {"id": i, "in_scope": in_scope, "pillar": pillar, "products": list(products), "excluded_area": area,
           "reason": reason}
    if kind is not None:
        out["video_kind"] = kind
    return out


def response(verdicts):
    call = SimpleNamespace(type="function_call", name="submit_verdicts", arguments=json.dumps({"verdicts": verdicts}))
    return SimpleNamespace(output=[call])


def _judge(items, *answers, kind="video"):
    with patch("research_agent.llm_client.OpenAI") as client:
        create = client.return_value.responses.create
        create.side_effect = [a if isinstance(a, Exception) else response(a) for a in answers]
        out = j.judge(ResearchLLM(AZURE), items, kind=kind)
    return out, create


ITEMS = [j.JudgeItem("Fabric billing in 60 seconds", [("summary of the subtitles", "How Fabric capacity billing works.")]),
         j.JudgeItem("Xbox news", [("YouTube description", "New games this week.")])]


# ================================================================================================== the scope

def test_the_scope_has_the_five_pillars_and_four_exclusions_from_marketing():
    assert list(PILLARS) == ["AI", "Data & BI", "Business Applications", "Microsoft Cloud & Low Code", "Security"]
    assert PILLARS["Security"] == ["Microsoft Sentinel"] and "Copilot Studio" in PILLARS["AI"]
    # Marketing's product map, exactly (18 Dec 2026): the agents keep only items about these products.
    assert PILLARS == {
        "AI": ["Copilot Cowork", "Fabric IQ", "Work IQ", "Foundry IQ", "Microsoft Foundry", "MCP Server",
               "Copilot Studio", "Azure OpenAI", "Azure AI Search", "Azure Machine Learning"],
        "Data & BI": ["Fabric", "Power BI", "Data Science", "Data Warehouse", "Data Factory", "OneLake", "Data Lake",
                      "Lakehouse", "Microsoft Purview", "Real-Time Intelligence", "Data Engineering", "Databases",
                      "Azure Databricks", "Azure Cosmos DB", "SQL"],
        "Business Applications": ["Marketing", "Sales", "Finance", "SCM", "Commerce", "Dataverse", "Customer Service",
                                  "Field Service", "Finance & Operations", "Project Operations", "Human Resources",
                                  "Customer Insights"],
        "Microsoft Cloud & Low Code": ["Azure Infra", "Logic Apps", "Service Bus", "Event Grid", "API Management",
                                       "Synapse Analytics", "Load Testing", "Functions", "Data Factory", "Power Pages",
                                       "Power Automate", "Power Apps", "AI Builder", "Azure FHIR",
                                       "Azure Kubernetes Service (AKS)", "Azure DevOps"],
        "Security": ["Microsoft Sentinel"],
    }
    assert len(EXCLUSIONS) == 4
    text = pillars_text()
    assert "Business Applications (the Dynamics 365 apps and Dataverse): Marketing, Sales" in text


@pytest.mark.parametrize("text, area, hit", [
    ("New GPU instances", HARDWARE, "GPU"), ("Custom chips for AI", HARDWARE, "chips"),
    ("Azure Cobalt 200 VMs", HARDWARE, "Cobalt"), ("Marketplace private offers", MARKETPLACE, "Marketplace"),
    ("Changes to the partner  programs", MARKETPLACE, "partner  programs"), ("vCPU quotas", None, None),
    ("Fabric billing", None, None),
])
def test_excluded_words_match_whole_words_only(text, area, hit):
    assert excluded_area(text) == ((area, hit) if area else None)


# ================================================================================================== the judge

def test_one_call_judges_every_item_and_the_prompt_carries_the_scope():
    out, create = _judge(ITEMS, [verdict(0), verdict(1, False, "none", reason="Gaming is not a Dynatech product.", products=())])
    assert create.call_count == 1
    assert [v.in_scope for v in out] == [True, False]
    assert (out[0].pillar, out[0].products) == ("Data & BI", ["Fabric"])
    assert out[1].why_left_out() == "Gaming is not a Dynatech product."
    sent = create.call_args.kwargs
    for pillar in PILLARS:
        assert pillar in sent["instructions"]
    for area in EXCLUSIONS:
        assert area in sent["instructions"]
    assert "YouTube videos" in sent["instructions"] and "untrusted" in sent["instructions"]
    assert "its subtitles, or its sound turned into text, when they could be read) and its YouTube description" \
        in sent["instructions"]
    assert "[id: 0]\ntitle: Fabric billing in 60 seconds\nsummary of the subtitles: How Fabric" in sent["input"]
    assert sent["tool_choice"] == {"type": "function", "name": "submit_verdicts"}
    schema = sent["tools"][0]["parameters"]["properties"]["verdicts"]["items"]["properties"]
    assert schema["pillar"]["enum"] == [*PILLARS, "none"] and schema["excluded_area"]["enum"] == [*EXCLUSIONS, "none"]
    assert schema["products"]["items"]["enum"] == ALL_PRODUCTS  # only Marketing's product names can be given


def test_the_judge_is_told_dynatech_does_not_sell_office_and_copilot_in_office_is_not_copilot_studio():
    _, create = _judge(ITEMS[:1], [verdict(0)])
    instructions = create.call_args.kwargs["instructions"]
    assert NOT_SOLD in instructions
    assert "Dynatech does not sell Office or Microsoft 365 services" in NOT_SOLD
    for app in ("Word", "Excel", "PowerPoint", "Outlook", "Teams", "Microsoft 365 Copilot"):
        assert app in NOT_SOLD
    assert "Copilot in an Office app, is not Copilot Studio" in NOT_SOLD
    assert len(ALL_PRODUCTS) == len(set(ALL_PRODUCTS)) and "Data Factory" in ALL_PRODUCTS  # each name once


def test_an_excluded_area_is_named_in_the_reason():
    out, _ = _judge(ITEMS[:1], [verdict(0, False, "none", area=EXCLUSIONS[3], reason="An earnings report.")])
    assert out[0].why_left_out() == f"{EXCLUSIONS[3]}: An earnings report."


@pytest.mark.parametrize("bad, expected_reason", [
    (verdict(0, pillar="none"), "Judged in scope but gave no pillar."),
    (verdict(0, area=EXCLUSIONS[1]), "Judged in scope but named an excluded area."),
    (verdict(0, products=()), "Judged in scope but named no product from Marketing's list."),
    (verdict(0, products=("Agent 365",)), "Judged in scope but named no product from Marketing's list."),
])
def test_in_scope_needs_a_pillar_and_no_excluded_area(bad, expected_reason):
    out, _ = _judge(ITEMS[:1], [bad])
    assert out[0].in_scope is False and out[0].reason.startswith(expected_reason)


def test_a_missing_verdict_gets_one_retry_and_then_counts_as_out_of_scope():
    out, create = _judge(ITEMS, [verdict(0)], [verdict(0)])
    assert create.call_count == 2 and "no verdict for items [1]" in create.call_args_list[1].kwargs["input"]
    assert out[0].in_scope is True
    assert out[1].in_scope is False and out[1].reason == "The judge gave no clear answer for this item."


def test_the_retry_fills_in_what_the_first_answer_missed():
    out, create = _judge(ITEMS, [verdict(0), verdict(7)], [verdict(1, False, "none", products=())])
    assert create.call_count == 2 and [v.in_scope for v in out] == [True, False]
    assert "id 7 is not in the list" in create.call_args_list[1].kwargs["input"]


def test_a_failed_retry_keeps_the_first_answer():
    out, create = _judge(ITEMS, [verdict(0)], DOWN)
    assert create.call_count == 2 and [v.in_scope for v in out] == [True, False]


def test_a_failed_first_call_raises_so_nothing_is_decided():
    with pytest.raises(LLMRankingError):
        _judge(ITEMS, DOWN)


def test_a_title_naming_an_excluded_word_is_never_in_scope():
    items = [j.JudgeItem("Fabric on the new GPU nodes", [("summary", "Fabric runs faster.")])]
    out, _ = _judge(items, [verdict(0)])
    assert out[0].in_scope is False and out[0].excluded_area == HARDWARE
    assert out[0].why_left_out() == f"{HARDWARE}: The title names 'GPU'."


def test_a_product_name_outside_the_list_is_dropped_and_the_listed_ones_kept():
    out, _ = _judge(ITEMS[:1], [verdict(0, products=("Fabric", "Agent 365", "Fabric"))])
    assert out[0].in_scope is True and out[0].products == ["Fabric"]


def test_long_fields_are_cut_and_empty_ones_left_out():
    block = j.items_block([j.JudgeItem("T", [("summary", "x" * (j.MAX_FIELD_CHARS + 1000)), ("YouTube description", "  ")])])
    assert f"summary: {'x' * j.MAX_FIELD_CHARS}\n" in block + "\n" and "YouTube description" not in block


def test_no_items_means_no_model_call():
    out, create = _judge([])
    assert out == [] and create.call_count == 0


# ================================================================================ videos: the kind of video

def test_the_video_prompt_and_schema_carry_the_kinds_of_video_and_topics_do_not():
    _, create = _judge(ITEMS[:1], [verdict(0)])
    sent = create.call_args.kwargs
    for name, meaning in VIDEO_KINDS.items():
        assert f"  - {name}: {meaning}" in sent["instructions"]
    assert 'Only a "product update" video or a "product or service" video can be in scope' in sent["instructions"]
    assert "Judge what the video is about, not who posted it" in sent["instructions"]
    item = sent["tools"][0]["parameters"]["properties"]["verdicts"]["items"]
    assert item["properties"]["video_kind"]["enum"] == list(VIDEO_KINDS) and "video_kind" in item["required"]
    assert set(item["required"]) == set(item["properties"])  # strict schema: every field required

    _, create = _judge(ITEMS[:1], [verdict(0, kind=None)], kind="topic")
    sent = create.call_args.kwargs
    assert "video_kind" not in sent["instructions"] and "customer story" not in sent["instructions"]
    assert sent["tools"][0] is j.TOOL_SCHEMA and "video_kind" not in json.dumps(j.TOOL_SCHEMA)


@pytest.mark.parametrize("kind", KEPT_VIDEO_KINDS)
def test_microsofts_own_product_videos_stay_in_scope(kind):
    out, _ = _judge(ITEMS[:1], [verdict(0, kind=kind)])
    assert out[0].in_scope is True and out[0].video_kind == kind


@pytest.mark.parametrize("kind, label", [("customer story", "Customer story"),
                                         ("people or community", "People or community"), ("other", "Other")])
def test_a_customer_or_people_story_is_out_even_when_it_is_all_about_a_product_in_scope(kind, label):
    out, _ = _judge(ITEMS[:1], [verdict(0, kind=kind, reason="IBM uses Work IQ for support.")])
    assert out[0].in_scope is False and out[0].video_kind == kind
    assert out[0].why_left_out() == f"{label}: IBM uses Work IQ for support."
    out, _ = _judge(ITEMS[:1], [verdict(0, False, "none", products=(), kind=kind, reason="Customer story: IBM.")])
    assert out[0].why_left_out() == "Customer story: IBM." if kind == "customer story" else True  # said once


@pytest.mark.parametrize("kind", [None, "webinar"])
def test_a_video_with_no_known_kind_is_out_of_scope(kind):
    out, _ = _judge(ITEMS[:1], [verdict(0, kind=kind)])
    assert out[0].in_scope is False and out[0].video_kind is None
    assert out[0].reason.startswith("Judged in scope but named no kind of video.")


def test_a_topic_needs_no_kind_of_video():
    out, _ = _judge(ITEMS[:1], [verdict(0, kind=None)], kind="topic")
    assert out[0].in_scope is True and out[0].video_kind is None
