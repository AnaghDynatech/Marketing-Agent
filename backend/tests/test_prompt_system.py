"""Visual Agent prompt system (visual_agent/prompt_system): slot mapping, determinism, layouts, limits, edits,
negative rules, adapters, references, carousels and the version lock. Pure code: no model, network or DB."""
from __future__ import annotations

import copy
import datetime as dt
import importlib
import json
import sys
from pathlib import Path

import pytest

from content_agent import llm_client as ca
from visual_agent.prompt_system import (
    LAYOUTS, PromptSystemError, apply_edit, available_models, build_carousel, build_prompt, load_layout, load_rules,
)
from visual_agent.prompt_system import adapters as adapter_registry
from visual_agent.prompt_system.art_direction import ART_CONSTRAINTS
from visual_agent.prompt_system.dates import date_warning, format_house_date
from visual_agent.prompt_system.eval.run_eval import CRITERIA, check_lock, prompt_scores
from visual_agent.prompt_system.slots import split_lines

PKG = Path(__file__).resolve().parents[1] / "visual_agent" / "prompt_system"
LOGO = {"role": "logo_lockup", "path": "data/assets/logo.png"}
KRUNAL = {"role": "speaker_photo", "name": "Krunal Patel", "path": "photos/Krunal Patel.jpg"}
MODELS = ["gpt-image-2", "MAI-Image-2.6"]


def sample(name: str) -> dict:
    return json.loads((PKG / "samples" / f"{name}.json").read_text(encoding="utf-8"))


def event(**kw):
    return build_prompt(sample("event_or_webinar"), "event_or_webinar", references=[LOGO, KRUNAL], **kw)


def graphic_strings(g: dict) -> list[str]:
    return [line for line in ca.graphic_text(g).split("\n")] + ([g["contact"]] if g.get("contact") else [])


# ---------- slot mapper ----------

@pytest.mark.parametrize("name,layout,refs", [
    ("event_or_webinar", "event_or_webinar", [LOGO, KRUNAL]),
    ("headline_boxes", "headline_boxes", [LOGO]),
    ("one_pager", "one_pager", [LOGO]),
])
def test_every_graphic_text_is_copied_exactly(name, layout, refs):
    g = sample(name)
    result = build_prompt(g, layout, references=refs)
    texts = {it["text"] for it in result["spec"]["text_items"]}
    assert texts == set(graphic_strings(g))
    for item in result["spec"]["text_items"]:
        if "lines" in item:
            assert " ".join(line["text"] for line in item["lines"]) == " ".join(item["text"].split())
            assert all(f"\"{line['text']}\"" in result["prompt_text"] for line in item["lines"])
        elif "parts" in item:
            assert f"\"{item['parts']['name']}\"" in result["prompt_text"]
        else:
            assert f"\"{item['text']}\"" in result["prompt_text"]


def test_the_seed_headline_splits_into_four_lines_bold_blue_then_regular_navy():
    item = event()["spec"]["text_items"][0]
    assert [line["text"] for line in item["lines"]] == [
        "Why the Next Generation", "of Supply Chains Will Be", "Built on Intelligence,", "Not Just Visibility"]
    assert [line["emphasis"] for line in item["lines"]] == [True, False, True, False]


def test_speaker_line_becomes_name_and_title_as_exact_substrings():
    speaker = next(it for it in event()["spec"]["text_items"] if it["zone"] == "speaker")
    assert speaker["parts"] == {"name": "Krunal Patel", "title": "Principal Consultant"}
    assert speaker["photo"] == 2


def test_a_missing_optional_slot_removes_its_element():
    g = sample("event_or_webinar") | {"subheadline": ""}
    result = build_prompt(g, "event_or_webinar", references=[LOGO, KRUNAL])
    assert "series_block" in result["spec"]["omitted_zones"]
    assert "- series block:" not in result["prompt_text"]
    assert "facts" in result["spec"]["omitted_zones"] and "- facts:" not in result["prompt_text"]


@pytest.mark.parametrize("layout,field", [("headline_boxes", "bottom_line"), ("headline_boxes", "headline"),
                                          ("one_pager", "cta_line"), ("event_or_webinar", "details")])
def test_a_missing_required_slot_raises_a_clear_error(layout, field):
    name = "event_or_webinar" if layout == "event_or_webinar" else layout
    g = sample(name) | {field: [] if field == "details" else ""}
    with pytest.raises(PromptSystemError, match=field.replace("_line", "") if field != "details" else "details"):
        build_prompt(g, layout, references=[LOGO])


def test_headline_lines_override_must_join_to_the_exact_headline():
    lines = ["Why the Next Generation of", "Supply Chains Will Be Built", "on Intelligence, Not Just Visibility"]
    result = event(overrides={"headline_lines": lines})
    assert [line["text"] for line in result["spec"]["text_items"][0]["lines"]] == lines
    with pytest.raises(PromptSystemError, match="exact"):
        event(overrides={"headline_lines": ["Why the Next Generation", "of Supply Chains"]})


def test_split_lines_is_balanced_and_loses_no_word():
    text = "Safeguard Your Microsoft Fabric & Power BI Capacities with Surge Protection (Preview)"
    for n in (1, 2, 3, 4):
        lines = split_lines(text, n)
        assert len(lines) == n and " ".join(lines) == text


# ---------- determinism ----------

@pytest.mark.parametrize("model", MODELS)
def test_same_inputs_give_byte_identical_output(model):
    a, b = event(model=model), event(model=model)
    assert a["spec_json"] == b["spec_json"] and a["prompt_text"] == b["prompt_text"] and a["cache_key"] == b["cache_key"]
    shuffled = dict(reversed(list(sample("event_or_webinar").items())))
    c = build_prompt(shuffled, "event_or_webinar", references=[LOGO, KRUNAL], model=model)
    assert c["spec_json"] == a["spec_json"] and c["prompt_text"] == a["prompt_text"]


def test_the_build_does_not_change_its_inputs():
    g, refs = sample("event_or_webinar"), [dict(LOGO), dict(KRUNAL)]
    before = copy.deepcopy((g, refs))
    event()
    build_prompt(g, "event_or_webinar", references=refs)
    assert (g, refs) == before


# ---------- every layout renders ----------

@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("layout", LAYOUTS)
def test_every_layout_renders_for_every_model(layout, model):
    name = {"carousel_cover": "carousel", "carousel_content": "carousel", "carousel_closing": "carousel"}.get(layout, layout)
    refs = [LOGO, KRUNAL] if layout == "event_or_webinar" else [LOGO]
    overrides = {"slide_index": 1} if layout == "carousel_content" else None
    result = build_prompt(sample(name), layout, references=refs, model=model, overrides=overrides)
    assert result["prompt_text"] and result["size"] and result["aspect_ratio"] in ("1:1", "4:5")
    assert set(result["versions"]) == {"brand", "layout", "rules", "adapter", "builder"}
    assert sum(prompt_scores(result, layout).values()) == 2 * len(CRITERIA)


def test_carousel_content_needs_a_valid_slide_index():
    with pytest.raises(PromptSystemError, match="slide_index"):
        build_prompt(sample("carousel"), "carousel_content", references=[LOGO])
    with pytest.raises(PromptSystemError, match="slide_index"):
        build_prompt(sample("carousel"), "carousel_content", references=[LOGO], overrides={"slide_index": 9})


def test_an_unknown_layout_platform_or_override_is_refused():
    with pytest.raises(PromptSystemError, match="unknown layout"):
        build_prompt(sample("one_pager"), "poster", references=[LOGO])
    with pytest.raises(PromptSystemError, match="no canvas for platform"):
        build_prompt(sample("one_pager"), "one_pager", references=[LOGO], overrides={"platform": "instagram"})
    with pytest.raises(PromptSystemError, match="unknown overrides"):
        build_prompt(sample("one_pager"), "one_pager", references=[LOGO], overrides={"font": "Arial"})


# ---------- limits ----------

def test_limits_are_enforced_without_truncation():
    long_headline = " ".join(["Word"] * 15)
    with pytest.raises(PromptSystemError, match="15 words; the limit is 14"):
        build_prompt(sample("one_pager") | {"headline": long_headline}, "one_pager", references=[LOGO])
    boxes = sample("headline_boxes")["boxes"]
    boxes[0] = {"title": "one two three four five six seven", "detail": ""}
    with pytest.raises(PromptSystemError, match="box 1 title has 7 words"):
        build_prompt(sample("headline_boxes") | {"boxes": boxes}, "headline_boxes", references=[LOGO])
    g = sample("one_pager")
    g["sections"][0]["body"] = " ".join(["word"] * 200)
    with pytest.raises(PromptSystemError, match="limit is 260"):
        build_prompt(g, "one_pager", references=[LOGO])


def test_layout_limits_equal_the_content_agent_limits():
    slot = lambda layout, name: next(s for s in load_layout(layout)["slots"] if s["name"] == name)  # noqa: E731
    assert slot("headline_boxes", "headline")["max_words"] == ca.HEADLINE_MAX_WORDS
    boxes = slot("headline_boxes", "boxes")
    assert (boxes["min_items"], boxes["max_items"]) == ca.BOX_COUNT
    assert (boxes["max_title_words"], boxes["max_detail_words"]) == (ca.BOX_TITLE_MAX_WORDS, ca.BOX_DETAIL_MAX_WORDS)
    assert slot("headline_boxes", "bottom_line")["max_words"] == ca.BOTTOM_LINE_MAX_WORDS
    cover = slot("carousel_cover", "headline")
    assert (cover["min_words"], cover["max_words"]) == ca.CAROUSEL_COVER_TITLE_WORDS
    assert slot("carousel_cover", "subheadline")["max_words"] == ca.CAROUSEL_COVER_LINE_MAX_WORDS
    content = slot("carousel_content", "slide")
    assert (content["min_items"], content["max_items"]) == ca.CAROUSEL_SLIDES
    assert (content["max_title_words"], content["max_body_words"]) == (ca.CAROUSEL_TITLE_MAX_WORDS, ca.CAROUSEL_BODY_MAX_WORDS)
    assert slot("carousel_closing", "cta")["max_words"] == ca.CTA_LINE_MAX_WORDS
    assert slot("one_pager", "headline")["max_words"] == ca.HEADLINE_MAX_WORDS
    assert slot("one_pager", "subheadline")["max_words"] == ca.ONE_PAGER_SUBHEAD_MAX_WORDS
    sections = slot("one_pager", "sections")
    assert (sections["min_items"], sections["max_items"]) == ca.ONE_PAGER_SECTIONS
    assert (sections["max_bullets"], sections["max_bullet_words"]) == (ca.ONE_PAGER_BULLETS_MAX, ca.ONE_PAGER_BULLET_MAX_WORDS)
    assert load_layout("one_pager")["total_max_words"] == ca.ONE_PAGER_TOTAL_MAX_WORDS
    details = slot("event_or_webinar", "details")
    assert (details["max_items"], details["max_words_each"]) == (ca.EVENT_DETAILS_MAX_LINES, ca.EVENT_DETAIL_MAX_WORDS)


@pytest.mark.parametrize("name", ["event_or_webinar", "headline_boxes", "one_pager", "carousel"])
def test_samples_are_valid_content_agent_graphics(name):
    assert ca.check_graphic(sample(name), name) == []


# ---------- edits ----------

def _diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(set(a) | set(b)) for d in _diff(a.get(k), b.get(k), f"{path}.{k}".lstrip("."))]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in _diff(x, y, f"{path}.{i}")]
    return [] if a == b else [path]


def test_an_edit_patch_changes_only_the_requested_fields():
    base = event(art_brief={"scene": "a robot at a control desk", "style": "soft blue light"})
    edited = apply_edit(base["spec_json"], {"art_brief.scene": "an automated warehouse at dusk"})
    assert _diff(base["spec"]["inputs"], edited["spec"]["inputs"]) == ["art_brief.scene"]
    assert edited["reference_files"] == base["reference_files"]
    assert edited["spec"]["text_items"] == base["spec"]["text_items"]
    assert edited["spec"]["lineage"]["edited_fields"] == ["art_brief.scene"]
    assert "an automated warehouse at dusk" in edited["prompt_text"].lower()


def test_an_edit_can_change_one_text_field_inside_a_list():
    base = build_prompt(sample("headline_boxes"), "headline_boxes", references=[LOGO])
    edited = apply_edit(base["spec"], {"graphic.boxes.1.title": "Reports stay fast"})
    assert _diff(base["spec"]["inputs"], edited["spec"]["inputs"]) == ["graphic.boxes.1.title"]
    assert "\"Reports stay fast\"" in edited["prompt_text"]


@pytest.mark.parametrize("path", ["references", "model", "layout", "graphic.contact", "overrides.platform", "brand_id"])
def test_an_edit_cannot_touch_logos_photos_model_or_layout(path):
    with pytest.raises(PromptSystemError, match="cannot be edited"):
        apply_edit(event()["spec"], {path: "x"})


def test_an_edited_text_still_obeys_the_limits():
    base = build_prompt(sample("headline_boxes"), "headline_boxes", references=[LOGO])
    with pytest.raises(PromptSystemError, match="limit"):
        apply_edit(base["spec"], {"graphic.bottom_line": " ".join(["word"] * 21)})


# ---------- rules, adapters, references ----------

@pytest.mark.parametrize("model", MODELS)
def test_every_negative_rule_and_rule_is_in_the_prompt(model):
    result = event(model=model)
    for negative in load_rules()["negative"]:
        assert negative in result["prompt_text"] and negative in result["negative_prompt"]
    assert "Render every text item exactly as given" in result["prompt_text"]
    assert "never generate, alter, retouch, restyle or re-light a face" in result["prompt_text"]
    assert ART_CONSTRAINTS in result["prompt_text"]


def test_content_team_avoid_items_join_the_negative_prompt():
    result = event(art_brief={"scene": "a conference hall", "avoid": ["any attendee's face"]})
    assert "any attendee's face" in result["negative_prompt"]


def test_adapters_format_and_request_differently():
    gpt, mai = event(model="gpt-image-2"), event(model="MAI-Image-2.6")
    assert "DO NOT INCLUDE\n- " in gpt["prompt_text"] and "\nAvoid: " not in gpt["prompt_text"]
    assert "\nAvoid: " in mai["prompt_text"] and "DO NOT INCLUDE" not in mai["prompt_text"]
    assert gpt["spec"]["request"]["api"] == "images.edit" and gpt["spec"]["request"]["size"] == "1536x1536"
    assert mai["spec"]["request"]["api"] == "POST /mai/v1/images/edits" and "width" not in mai["spec"]["request"]
    assert mai["spec"]["request"]["web_grounding"] is False and mai["spec"]["request"]["auto_aspect_ratio"] is False
    assert gpt["versions"]["adapter"] and gpt["cache_key"] != mai["cache_key"]


def test_adapters_pick_valid_sizes():
    gpt, mai = adapter_registry.get_adapter("gpt-image-2"), adapter_registry.get_adapter("mai-image-2.6")
    assert (gpt.choose_size(1080, 1350).width % 16, gpt.choose_size(1080, 1350).height % 16) == (0, 0)
    big = mai.choose_size(2048, 2560)
    assert big.adjusted and big.width * big.height <= 2_359_296 and min(big.width, big.height) >= 768
    assert not mai.choose_size(1536, 1536).adjusted
    with pytest.raises(PromptSystemError):
        gpt.choose_size(4000, 1000)


def test_reference_files_are_listed_logo_first_and_described():
    result = event()
    assert result["reference_files"] == [LOGO["path"], KRUNAL["path"]]
    assert "Attached image 1: the supplied DynaTech | Systems lockup" in result["prompt_text"]
    assert "Attached image 2: a photo of Krunal Patel" in result["prompt_text"]


def test_a_model_reference_limit_is_never_exceeded_silently():
    g = sample("event_or_webinar") | {"details": ["A One, x", "B Two, y", "21st July, 2026"]}
    refs = [LOGO] + [{"role": "speaker_photo", "name": n, "path": f"{n}.jpg"} for n in ("A One", "B Two", "C Three", "D Four", "E Five")]
    with pytest.raises(PromptSystemError, match="at most 5 reference images"):
        build_prompt(g, "event_or_webinar", references=refs, model="MAI-Image-2.6")


@pytest.mark.parametrize("refs,message", [
    ([], "exactly one logo_lockup"),
    ([LOGO, LOGO], "exactly one logo_lockup"),
    ([LOGO, {"role": "speaker_photo", "path": "x.jpg"}], "needs the person's name"),
    ([LOGO, {"role": "badge", "path": "x.png"}], "role"),
    ([LOGO, {"role": "speaker_photo", "name": "Satya Nadella", "path": "x.jpg"}], "no detail line names"),
])
def test_reference_rules(refs, message):
    with pytest.raises(PromptSystemError, match=message):
        build_prompt(sample("event_or_webinar"), "event_or_webinar", references=refs)


def test_speaker_photos_are_refused_outside_the_event_layout():
    with pytest.raises(PromptSystemError, match="only used by the event_or_webinar"):
        build_prompt(sample("one_pager"), "one_pager", references=[LOGO, KRUNAL])


def test_alt_text_comes_from_the_slots():
    alt = event()["alt_text"]
    assert alt.startswith("Event or webinar poster") and "Krunal Patel, Principal Consultant." in alt


# ---------- carousel ----------

@pytest.mark.parametrize("model", MODELS)
def test_carousel_slides_share_one_style_block_order_and_files(model):
    result = build_carousel(sample("carousel"), model=model, references=[LOGO])
    slides = result["slides"]
    assert result["order"] == ["carousel_cover", "carousel_content:1", "carousel_content:2", "carousel_content:3",
                               "carousel_content:4", "carousel_closing"]
    assert len({s["spec"]["style_block_sha256"] for s in slides}) == 1
    assert len({tuple(s["reference_files"]) for s in slides}) == 1
    style_line = "Every slide of this carousel uses exactly this style"
    assert all(style_line in s["prompt_text"] for s in slides)
    titles = [s["spec"]["text_items"][0]["text"] for s in slides[1:-1]]
    assert titles == [sl["title"] for sl in sample("carousel")["slides"]]


# ---------- dates ----------

@pytest.mark.parametrize("day,text", [((2026, 7, 21), "21st July, 2026"), ((2026, 8, 4), "04th August, 2026"),
                                      ((2026, 4, 11), "11th April, 2026"), ((2026, 6, 22), "22nd June, 2026"),
                                      ((2026, 2, 3), "03rd February, 2026")])
def test_house_date_format(day, text):
    assert format_house_date(dt.date(*day)) == text


def test_dates_are_never_rewritten_only_flagged():
    assert date_warning("21st July, 2026") is None
    assert date_warning("October 11–15, 2026") is None
    assert "house format" in date_warning("24th February 2026")
    g = sample("event_or_webinar") | {"details": ["Krunal Patel, Principal Consultant", "24th February 2026"]}
    result = build_prompt(g, "event_or_webinar", references=[LOGO, KRUNAL])
    assert "\"24th February 2026\"" in result["prompt_text"] and any("house format" in w for w in result["warnings"])


# ---------- art brief ----------

def test_quoted_text_and_links_are_stripped_from_the_art_brief():
    result = event(art_brief={"scene": 'a billboard that says "BUY NOW" next to www.example.com in a city'})
    assert "BUY NOW" not in result["prompt_text"] and "example.com" not in result["prompt_text"]
    assert any("quoted text or links were removed" in w for w in result["warnings"])


# ---------- adapters are one file each; versions lock ----------

def test_a_new_model_adapter_is_one_new_file(tmp_path, monkeypatch):
    (tmp_path / "flux_test.py").write_text(
        "from visual_agent.prompt_system.adapters.gpt_image_2 import GptImage2Adapter\n"
        "class FluxTest(GptImage2Adapter):\n"
        "    name = 'FLUX-test'\n    version = '0.1.0'\n    max_references = 4\n"
        "ADAPTER = FluxTest()\n", encoding="utf-8")
    monkeypatch.setattr(adapter_registry, "__path__", [*adapter_registry.__path__, str(tmp_path)])
    monkeypatch.setattr(adapter_registry, "_REGISTRY", None)
    try:
        assert "FLUX-test" in available_models()
        assert event(model="flux-test")["versions"]["adapter"] == "0.1.0"
    finally:
        sys.modules.pop("visual_agent.prompt_system.adapters.flux_test", None)
    importlib.invalidate_caches()


def test_versions_lock_is_current():
    """Any change to brand/rules/layouts/adapters/builder must bump its version, re-run the eval and update the
    lock: python -m visual_agent.prompt_system.eval.run_eval --update-lock"""
    assert check_lock() == []
