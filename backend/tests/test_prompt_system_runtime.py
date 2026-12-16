"""Prompt system at runtime: the feature switch in app/routers/content.py (off = classic path, unchanged), the
pipeline with a mocked art-direction LLM and image model, spec storage, the art-direction LLM call, and the
post-generation check hook. No real model, network or database."""
from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

import app.routers.content as content
from visual_agent.prompt_system import build_prompt, pipeline
from visual_agent.prompt_system.adapters import get_adapter
from visual_agent.prompt_system.art_direction import ArtDirectionError, ArtDirectionLLM
from visual_agent.prompt_system.checks import NoOcr, run_checks

PKG = Path(__file__).resolve().parents[1] / "visual_agent" / "prompt_system"
EVENT = json.loads((PKG / "samples" / "event_or_webinar.json").read_text(encoding="utf-8"))
COMMON = dict(industry_name="Manufacturing", platform_name="LinkedIn", topic_name="Supply chains", caption="c",
              short_brief="s", hashtags=["Dynamics365"], image_text="Why the Next Generation", brand_name="DynaTech",
              brand_file_link="logo.png", other_assets=[], visual_direction={"primary_visual": "a control room"})


def png(size=(1536, 1536), color="white") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


class FakeArtLLM:
    def __init__(self, scene="a robot at a supply chain control desk"):
        self.scene, self.calls = scene, []

    def write_brief(self, **kwargs):
        self.calls.append(kwargs)
        return {"scene": self.scene, "style": "soft blue light", "avoid": []}


# ---------- the switch in app/routers/content.py ----------

def _classic_mocks(monkeypatch):
    calls = {}
    monkeypatch.setattr(content, "ImagePromptLLM", lambda cfg: SimpleNamespace(write_brief=lambda **kw: calls.setdefault("brief", "classic brief")))
    monkeypatch.setattr(content, "VisualAgent", lambda cfg: SimpleNamespace(generate_image=lambda brief: png((64, 64))))
    monkeypatch.setattr(content, "render_layers", lambda *a, **k: png((64, 64)))
    monkeypatch.setattr(content, "save_generated_image", lambda data: "saved.png")
    monkeypatch.setattr(content.prompt_system, "generate", lambda **kw: pytest.fail("prompt system must not run"))
    return calls


@pytest.mark.parametrize("switch", ["", "off", "false", "0"])
def test_switch_off_runs_the_classic_path_even_with_a_graphic(monkeypatch, switch):
    monkeypatch.setenv("VISUAL_PROMPT_SYSTEM", switch)
    calls = _classic_mocks(monkeypatch)
    brief, background, layers, link = content._generate_image_for_post(**COMMON, layout="event_or_webinar", graphic=EVENT)
    assert calls["brief"] == "classic brief" and brief == "classic brief"
    assert background == "saved.png" and link == "saved.png" and layers


def test_switch_on_still_uses_the_classic_path_for_other_platforms_or_no_graphic(monkeypatch):
    monkeypatch.setenv("VISUAL_PROMPT_SYSTEM", "on")
    _classic_mocks(monkeypatch)
    content._generate_image_for_post(**(COMMON | {"platform_name": "Instagram"}), layout="event_or_webinar", graphic=EVENT)
    content._generate_image_for_post(**COMMON, layout="event_or_webinar", graphic={})
    content._generate_image_for_post(**COMMON)


def test_switch_on_makes_one_complete_image_and_saves_its_spec(monkeypatch, tmp_path):
    monkeypatch.setenv("VISUAL_PROMPT_SYSTEM", "on")
    monkeypatch.setattr(content, "ImagePromptLLM", lambda cfg: pytest.fail("classic path must not run"))
    build = build_prompt(EVENT, "event_or_webinar", references=[{"role": "logo_lockup", "path": "data/assets/logo.png"}],
                         art_brief="a control room")
    seen = {}

    def fake_generate(**kw):
        seen.update(kw)
        return pipeline.Outcome(b"PNG", build, {"spec": build["spec"], "versions": build["versions"], "warnings": []})

    monkeypatch.setattr(content.prompt_system, "generate", fake_generate)
    monkeypatch.setattr(content, "save_generated_image", lambda data: "new.png")
    monkeypatch.setattr(content, "resolve_generated_image_path", lambda name: tmp_path / name)
    brief, background, layers, link = content._generate_image_for_post(**COMMON, layout="event_or_webinar", graphic=EVENT)
    assert (background, layers, link) == (None, [], "new.png")
    assert "a control room" in brief and seen["content_layout"] == "event_or_webinar"
    saved = json.loads((tmp_path / "new.prompt.json").read_text(encoding="utf-8"))
    assert saved["versions"] == build["versions"]


def test_switch_on_without_a_logo_asks_for_one(monkeypatch):
    monkeypatch.setenv("VISUAL_PROMPT_SYSTEM", "on")
    with pytest.raises(content.HTTPException) as err:
        content._generate_image_for_post(**(COMMON | {"brand_file_link": None}), layout="event_or_webinar", graphic=EVENT)
    assert err.value.status_code == 422 and "logo" in err.value.detail


def test_the_spec_goes_to_audit_log_only_for_prompt_system_images(monkeypatch, tmp_path):
    monkeypatch.setattr(content, "resolve_generated_image_path", lambda name: tmp_path / name)
    added = []
    session = SimpleNamespace(add=added.append)
    content._save_prompt_spec_audit(session, 1, "5:LinkedIn:2", "classic.png")
    content._save_prompt_spec_audit(session, 1, "5:LinkedIn:2", None)
    assert added == []
    pipeline.save_spec(tmp_path / "ps.png", {"spec": {"a": 1}, "versions": {"builder": "1.0.0"}})
    content._save_prompt_spec_audit(session, 1, "5:LinkedIn:2", "ps.png")
    assert len(added) == 1 and added[0].action == "image_prompt_spec" and added[0].entity_id == "5:LinkedIn:2"
    assert added[0].details["versions"] == {"builder": "1.0.0"} and added[0].details["image_link"] == "ps.png"


# ---------- pipeline ----------

def test_speaker_photos_are_matched_by_the_name_in_a_detail_line(tmp_path):
    assets = [
        {"name": "Krunal Patel Black BG", "asset_type": "person", "file_link": "k.jpg"},
        {"name": "Krunal Patel White BG", "asset_type": "person", "file_link": "k2.jpg"},  # same person: first wins
        {"name": "Mehul Thacker Black BG", "asset_type": "person", "file_link": "m.jpg"},  # not named in the post
        {"name": "Krunal Patel vector", "asset_type": "person", "file_link": "k.svg"},  # not a photo file
        {"name": "DT logo", "asset_type": "logo", "file_link": "l.png"},
    ]
    warnings = []
    refs = pipeline.speaker_references(assets, EVENT, "event_or_webinar", lambda link: tmp_path / link, warnings)
    assert refs == [{"role": "speaker_photo", "path": str(tmp_path / "k.jpg"), "name": "Krunal Patel"}]
    assert pipeline.speaker_references(assets, EVENT, "one_pager", lambda link: tmp_path / link, warnings) == []


def test_extra_speakers_stay_as_text_with_a_warning(tmp_path):
    g = EVENT | {"details": ["A One, x", "B Two, y", "C Three, z"]}
    assets = [{"name": n, "asset_type": "person", "file_link": f"{n}.png"} for n in ("A One", "B Two", "C Three")]
    warnings = []
    refs = pipeline.speaker_references(assets, g, "event_or_webinar", lambda link: tmp_path / link, warnings)
    assert [r["name"] for r in refs] == ["A One", "B Two"] and "C Three" in warnings[0]


def test_generate_builds_calls_the_model_once_and_checks(monkeypatch, tmp_path):
    monkeypatch.setenv("VISUAL_PROMPT_SYSTEM_MODEL", "gpt-image-2")
    logo = tmp_path / "data" / "logo.png"
    logo.parent.mkdir()
    Image.new("RGB", (200, 20), "navy").save(logo)
    calls = []
    monkeypatch.setattr(type(get_adapter("gpt-image-2")), "generate",
                        lambda self, prompt, size, files: calls.append((size, files)) or png())
    art = FakeArtLLM()
    outcome = pipeline.generate(graphic=EVENT, content_layout="event_or_webinar", platform_name="LinkedIn",
                                industry_name="Manufacturing", topic_name="Supply chains", visual_direction=None,
                                logo_path=logo, speakers=[], base_dir=tmp_path, art_llm=art)
    assert len(calls) == 1 and len(art.calls) == 1
    assert calls[0][1] == [logo] and (calls[0][0].width, calls[0][0].height) == (1536, 1536)
    assert outcome.build["reference_files"] == ["data/logo.png"]  # stored relative: no machine path in the spec
    assert outcome.record["versions"]["builder"] and {c["name"] for c in outcome.record["checks"]} >= {"size", "logo_present"}


def test_an_edit_regeneration_changes_only_the_art_and_keeps_the_files(monkeypatch, tmp_path):
    monkeypatch.setattr(type(get_adapter("gpt-image-2")), "generate", lambda self, prompt, size, files: png())
    previous = build_prompt(EVENT, "event_or_webinar", references=[{"role": "logo_lockup", "path": "data/logo.png"}],
                            art_brief={"scene": "a robot at a control desk", "style": "soft blue light"})
    art = FakeArtLLM(scene="the same robot, now in a warehouse")
    outcome = pipeline.generate(graphic=EVENT, content_layout="event_or_webinar", platform_name="LinkedIn",
                                industry_name="M", topic_name="T", visual_direction=None, logo_path=tmp_path / "x.png",
                                speakers=[], base_dir=tmp_path, edit_request="put it in a warehouse",
                                previous_spec=previous["spec"], art_llm=art)
    assert art.calls[0]["edit_request"] == "put it in a warehouse"
    assert art.calls[0]["previous_scene"] == "a robot at a control desk"
    new_inputs, old_inputs = outcome.build["spec"]["inputs"], previous["spec"]["inputs"]
    assert new_inputs["art_brief"]["scene"] == "the same robot, now in a warehouse"
    assert {k: v for k, v in new_inputs.items() if k != "art_brief"} == {k: v for k, v in old_inputs.items() if k != "art_brief"}
    assert outcome.build["spec"]["lineage"]["edited_fields"] == ["art_brief.scene", "art_brief.style"]


def test_spec_sidecar_round_trip(tmp_path):
    assert pipeline.load_spec(tmp_path / "none.png") is None
    pipeline.save_spec(tmp_path / "a.png", {"spec": {"x": "é"}})
    assert pipeline.load_spec(tmp_path / "a.png") == {"spec": {"x": "é"}}


# ---------- art-direction LLM (mocked client) ----------

def _llm_with(output):
    llm = ArtDirectionLLM.__new__(ArtDirectionLLM)
    llm._config = SimpleNamespace(deployment="text-model")
    captured = {}

    def create(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(output=output)

    llm._client = SimpleNamespace(responses=SimpleNamespace(create=create))
    return llm, captured


def test_art_direction_llm_returns_scene_and_style_with_the_hard_rules_in_its_instructions():
    call = SimpleNamespace(type="function_call", name="submit_art_brief",
                           arguments=json.dumps({"scene": "A warehouse at dusk", "style": "soft blue light"}))
    llm, captured = _llm_with([call])
    brief = llm.write_brief(display_name="DynaTech Systems", topic_name="T", industry="Retail", graphic_text="Headline",
                            visual_direction={"primary_visual": "a warehouse", "avoid": ["competitor logos"]})
    assert brief == {"scene": "A warehouse at dusk", "style": "soft blue light", "avoid": ["competitor logos"]}
    rules = captured["instructions"]
    for phrase in ("no readable text", "no logos", "no people, faces or hands", "dashboards show abstract shapes"):
        assert phrase in rules
    assert captured["tool_choice"] == {"type": "function", "name": "submit_art_brief"}
    assert "<data>" in rules  # post text is framed as data, not instructions


def test_art_direction_llm_without_a_tool_call_is_an_error():
    llm, _ = _llm_with([SimpleNamespace(type="message")])
    with pytest.raises(ArtDirectionError):
        llm.write_brief(display_name="D", topic_name="T", industry="I", graphic_text="H")


# ---------- check hook ----------

def _build_for_checks():
    return build_prompt(EVENT, "event_or_webinar", references=[{"role": "logo_lockup", "path": "data/logo.png"}])


def test_checks_warn_on_a_wrong_size_and_never_raise():
    results = {c["name"]: c for c in run_checks(png((1024, 768)), _build_for_checks())}
    assert results["aspect_ratio"]["status"] == "warn" and results["size"]["status"] == "warn"
    assert results["exact_text"]["status"] == "not_checked" and results["no_extra_text"]["status"] == "not_checked"
    assert run_checks(b"not an image", _build_for_checks())[0]["status"] == "warn"


def test_logo_check_finds_the_logo_in_its_zone_and_warns_when_missing(tmp_path):
    logo_path = tmp_path / "logo.png"
    logo = Image.new("RGB", (400, 40), "white")
    for x in range(0, 400, 25):  # a distinctive pattern
        logo.paste((38, 51, 103), (x, 5, x + 12, 35))
    logo.paste((29, 153, 213), (300, 10, 390, 30))
    logo.save(logo_path)
    build = _build_for_checks()
    canvas = Image.new("RGB", (1536, 1536), "white")
    placed = logo.resize((int(1536 * 0.48), int(1536 * 0.48 * 40 / 400)))
    canvas.paste(placed, (int(1536 * 0.08), int(1536 * 0.07)))
    buf = io.BytesIO()
    canvas.save(buf, format="PNG")
    found = {c["name"]: c for c in run_checks(buf.getvalue(), build, logo_path)}
    assert found["logo_present"]["status"] == "pass"
    blank = {c["name"]: c for c in run_checks(png(), build, logo_path)}
    assert blank["logo_present"]["status"] == "warn"


def test_a_real_ocr_engine_can_be_plugged_in():
    class FakeOcr:
        available = True

        def read_lines(self, image):
            return ["Why the Next Generation of Supply Chains Will Be Built on Intelligence, Not Just Visibility",
                    "Agile Navigator Insights", "Krunal Patel, Principal Consultant", "21st July, 2026",
                    "sales@dynatechconsultancy.com | www.dynatechconsultancy.com", "LOREM IPSUM"]

    results = {c["name"]: c for c in run_checks(png(), _build_for_checks(), ocr=FakeOcr())}
    assert results["exact_text"]["status"] == "pass"
    assert results["no_extra_text"]["status"] == "warn" and "lorem ipsum" in results["no_extra_text"]["detail"]
    assert isinstance(NoOcr().read_lines(None), list)
