"""Post designs (18 Dec 2026): the picture in its own frame and the text beside it, never over it, in a design that
changes from image to image (visual_agent/post_design.py). No network, no database and no model: the Image Prompt
agent and the image model are fakes; images are made in memory."""
from __future__ import annotations

import copy
import io
import random
from types import SimpleNamespace

import pytest
from PIL import Image

from app.routers import content as content_router
from tests.test_content_one_pager import GRAPHIC
from visual_agent import image_prompt_client as ipc
from visual_agent import post_design as pd
from visual_agent import styled_text as st
from visual_agent.compositor import render_layers

CONTACT = "sales@dynatechconsultancy.com | www.dynatechconsultancy.com"
ONE_PAGER = {**copy.deepcopy(GRAPHIC), "contact": CONTACT}
TEXT = pd.post_text(ONE_PAGER, label="NOW AVAILABLE")
LONG = pd.post_text({**ONE_PAGER, "headline": "Dynamics 365 Field Service: AI Scheduling, Asset Maintenance and "
                                              "Mobile Capabilities"}, label="NOW IN PREVIEW")
SIZES = [(1024, 1024), (1024, 1536), (1536, 1024)]
INDIGO_RGB = (0x26, 0x33, 0x67)


def _png(color=(200, 30, 30), size=(1024, 1024)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="PNG")
    return out.getvalue()


def _box(layer, size) -> tuple[float, float, float, float]:
    w, h = size
    return layer["x"] * w, layer["y"] * h, (layer["x"] + layer["width"]) * w, (layer["y"] + layer["height"]) * h


def _overlap(a, b) -> bool:
    return a[0] < b[2] - 1 and b[0] < a[2] - 1 and a[1] < b[3] - 1 and b[1] < a[3] - 1


def _frame(plan, size=(1024, 1024)) -> tuple[float, float, float, float]:
    return _box(plan.frame, size)


def _draw(plan, picture: bytes) -> Image.Image:
    """The finished image: the page with the framed picture, and every layer on it."""
    background = pd.compose_background(picture, plan)
    return Image.open(io.BytesIO(render_layers(background, plan.layers, _no_resolve))).convert("RGB")


def _panel(plan):
    panel, = [layer for layer in plan.layers if layer.get("design")]
    return panel


def _texts(plan, style=None):
    return [layer for layer in plan.layers if layer["type"] == "text" and (style is None or layer["style"] == style)]


def _no_resolve(link):
    raise FileNotFoundError(link)


# ---- what the panel says ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("headline, expected", [
    ("Phishing Detection for Power Pages: Safer Public Sites by Default",
     "Phishing Detection for Power Pages\nSafer Public Sites by Default"),
    ("Teams Phone Extensibility for Dynamics 365 Contact Center",
     "Teams Phone Extensibility\nfor Dynamics 365 Contact Center"),
    ("Fake Logins, Caught Early. Your Sites Stay Trusted.", "Fake Logins, Caught Early.\nYour Sites Stay Trusted."),
    ("Enhance Quality Compliance with Dynamics 365", "Enhance Quality Compliance\nwith Dynamics 365"),
    ("Copilot in Power Pages", "Copilot in Power Pages"),  # "in" would leave one word before it
    ("GPT-5: New", "GPT-5: New"),  # one word before the colon
])
def test_the_headline_is_split_where_marketings_one_pagers_split_it(headline, expected):
    assert pd.split_title(headline) == expected


def test_key_points_are_the_items_lead_words_how_it_helps_first():
    assert pd.key_points(ONE_PAGER) == ["Always-on scanning", "Immediate action", "Clear alerts"]
    assert pd.key_points(ONE_PAGER, limit=6)[3:] == ["Quick recovery", "Peace of mind", "Fake login pages"]


def test_a_short_bullet_is_a_point_as_it_is_and_a_long_one_without_lead_words_is_skipped():
    graphic = {"sections": [{"bullets": [
        "Faster scheduling for field teams.",
        "A very long bullet with no lead words that keeps going far past what a key point can hold",
        "Faster scheduling for field teams",  # the same point again
    ]}], "boxes": [{"title": "Lower cost", "detail": "x"}], "slides": [{"title": "Fewer errors", "body": "y"}]}
    assert pd.key_points(graphic) == ["Faster scheduling for field teams", "Lower cost", "Fewer errors"]
    assert pd.key_points({"details": ["One", "Two"]}) == ["One", "Two"]
    assert pd.key_points(None) == []


def test_the_headline_and_subheadline_come_from_image_text_when_it_has_them():
    text = pd.post_text(ONE_PAGER, "Edited Headline\nEdited sub.", "NEW")
    assert (text.headline, text.subheadline, text.label) == ("Edited Headline", "Edited sub.", "NEW")
    assert text.cta == GRAPHIC["cta_line"] and text.contact == CONTACT and len(text.points) == 3
    assert pd.post_text(ONE_PAGER).headline == GRAPHIC["headline"]
    assert pd.post_text(ONE_PAGER, "Only a headline").subheadline == GRAPHIC["subheadline"]


# ---- choosing a design ------------------------------------------------------------------------------------------

def test_there_are_48_designs_and_each_key_reads_back():
    assert len(pd.DESIGNS) == 48 == len({d.key for d in pd.DESIGNS})
    assert all(pd.Design.parse(d.key) == d for d in pd.DESIGNS)
    assert pd.Design.parse("middle-glass-tab") is None and pd.Design.parse(None) is None


def test_a_new_image_avoids_the_posts_other_designs():
    used = ["left-indigo-tab"]
    for seed in range(30):
        chosen = pd.choose_design(used, random.Random(seed))
        # a zone, surface and shape the post does not use yet
        assert (chosen.zone, chosen.surface, chosen.shape) != ("left", "indigo", "tab")
        assert chosen.zone != "left" and chosen.surface != "indigo" and chosen.shape != "tab"


def test_designs_still_come_when_every_one_is_used_and_odd_keys_are_ignored():
    everything = [d.key for d in pd.DESIGNS]
    assert pd.choose_design(everything, random.Random(1)) in pd.DESIGNS
    assert pd.choose_design(everything[:-1] + ["junk", ""], random.Random(1)) == pd.DESIGNS[-1]


@pytest.mark.parametrize("size, zones", [((1536, 1024), {"left", "right"}), ((1024, 1536), {"top", "bottom"}),
                                         ((1024, 1024), set(pd.ZONES))])
def test_the_text_sits_along_the_pages_longer_side(size, zones):
    seen = {pd.choose_design((), random.Random(seed), size=size).zone for seed in range(200)}
    assert seen == zones
    used = [d.key for d in pd.DESIGNS if d.zone in zones]  # every fitting design used: they come round again
    assert pd.choose_design(used, random.Random(1), size=size).zone in zones


def test_the_first_image_can_get_any_design():
    seen = {pd.choose_design((), random.Random(seed)).key for seed in range(400)}
    assert len(seen) > 40


# ---- the plan ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("design", pd.DESIGNS, ids=lambda d: d.key)
def test_every_design_keeps_all_text_off_the_picture(design, size):
    plan = pd.plan_design(TEXT, design, brand_file_link="logo.png", size=size)
    w, h = size
    frame = _frame(plan, size)
    assert -0.5 <= frame[0] and -0.5 <= frame[1] and frame[2] <= w + 0.5 and frame[3] <= h + 0.5  # on the page
    assert (frame[2] - frame[0]) * (frame[3] - frame[1]) >= 0.5 * w * h  # the picture is the larger part
    panel = _panel(plan)
    x0, y0, x1, y1 = _box(panel, size)
    assert not _overlap((x0, y0, x1, y1), frame)
    assert panel["design"] == design.key and (panel["type"] == "panel") == (design.surface == "glass")
    assert plan.picture_size in pd.PICTURE_SIZES

    boxes = [_box(layer, size) for layer in plan.layers if layer["type"] in ("text", "logo", "asset")]
    for layer in plan.layers:  # every layer in the text area and none on the picture
        box = _box(layer, size)
        assert x0 - 1 <= box[0] and box[2] <= x1 + 1 and y0 - 1 <= box[1] and box[3] <= y1 + 1, layer
        assert not _overlap(box, frame), layer
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not _overlap(a, b)
    for layer in _texts(plan):  # each text fits its box at its planned size
        extent = st.measure(layer["text"], layer["style"], int(layer["width"] * w), round(layer["size"] * h))
        assert extent.height <= int(layer["height"] * h) + 1 and extent.width <= int(layer["width"] * w) + 1
    # the headline stays, as do the call to action and the key points
    assert [t["style"] for t in _texts(plan)].count("title") == 1
    assert _texts(plan, "button") and _texts(plan, "points")
    assert all(not item.startswith("the key point") for item in plan.left_out)


@pytest.mark.parametrize("design", pd.DESIGNS, ids=lambda d: d.key)
def test_on_a_square_page_the_picture_is_asked_for_in_its_frames_shape(design):
    plan = pd.plan_design(TEXT, design, brand_file_link="logo.png")
    x0, y0, x1, y1 = _frame(plan)
    frame_ratio, picture_ratio = (x1 - x0) / (y1 - y0), plan.picture_size[0] / plan.picture_size[1]
    assert 1 - min(frame_ratio / picture_ratio, picture_ratio / frame_ratio) <= 0.05  # at most 5% trimmed
    assert (picture_ratio < 1) == (design.zone in ("left", "right"))  # portrait beside the text, landscape else
    text_share = 1 - (x1 - x0) * (y1 - y0) / 1024 ** 2
    assert 0.3 <= text_share <= 0.45


def _assert_text_off_the_picture(plan, size):
    frame, area = _frame(plan, size), _box(_panel(plan), size)
    for layer in plan.layers:
        box = _box(layer, size)
        assert area[0] - 1 <= box[0] and box[2] <= area[2] + 1 and area[1] - 1 <= box[1] and box[3] <= area[3] + 1
        assert not _overlap(box, frame), layer


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("design", pd.DESIGNS, ids=lambda d: d.key)
def test_a_headline_too_long_for_the_space_never_reaches_the_picture(design, size):
    for text in (LONG, pd.post_text({**ONE_PAGER, "headline": "Word " * 80})):
        _assert_text_off_the_picture(pd.plan_design(text, design, brand_file_link="logo.png", size=size), size)


@pytest.mark.parametrize("size, zone", [((1536, 1024), "left"), ((1024, 1536), "top")])
def test_on_a_page_that_is_not_square_the_frame_is_about_square(size, zone):
    plan = pd.plan_design(TEXT, pd.Design(zone, "white", "tab"), brand_file_link="logo.png", size=size)
    assert plan.picture_size == (1024, 1024)
    x0, y0, x1, y1 = _frame(plan, size)
    assert 0.9 <= (x1 - x0) / (y1 - y0) <= 1.1


def test_a_long_headline_on_a_short_text_area_is_made_smaller_not_left_out():
    plan = pd.plan_design(LONG, pd.Design("top", "indigo", "card"), brand_file_link="logo.png", size=(1536, 1024))
    assert "(text smaller than usual)" in plan.left_out and _texts(plan, "title")


def test_side_panels_stack_everything_and_keep_it_all():
    plan = pd.plan_design(TEXT, pd.Design("left", "white", "split"), brand_file_link="logo.png")
    assert plan.left_out == []
    order = [layer.get("style") or layer["type"] for layer in sorted(plan.layers, key=lambda layer: layer["y"])
             if layer["type"] in ("text", "logo")]
    assert order == ["logo", "label", "title", "sub", "points", "button", "note"]
    title, = _texts(plan, "title")
    assert title["text"].replace("\n", " ") == GRAPHIC["headline"]
    points, = _texts(plan, "points")
    assert points["text"].split("\n") == ["Always-on scanning", "Immediate action", "Clear alerts"]
    button, = _texts(plan, "button")
    assert button["text"] == GRAPHIC["cta_line"]


@pytest.mark.parametrize("zone, tab_corner", [("left", "bl"), ("right", "br"), ("top", "tr"), ("bottom", "br")])
def test_the_picture_sits_opposite_the_text_with_its_rounded_corners_facing_in(zone, tab_corner):
    plans = {shape: pd.plan_design(TEXT, pd.Design(zone, "cream", shape), brand_file_link="logo.png")
             for shape in pd.SHAPES}
    for shape, plan in plans.items():
        frame, panel = _frame(plan), _box(_panel(plan), (1024, 1024))
        if zone == "left":
            assert panel[2] <= frame[0] + 1
        elif zone == "right":
            assert frame[2] <= panel[0] + 1
        elif zone == "top":
            assert panel[3] <= frame[1] + 1
        else:
            assert frame[3] <= panel[1] + 1
        margins = [frame[0], frame[1], 1024 - frame[2], 1024 - frame[3]]
        if shape == "card":  # floats with a margin, two opposite corners rounded
            assert min(margins) > 20 and plan.frame["corners"] == ["tl", "br"]
        elif shape == "tab":  # runs off two edges; the one large rounded corner is the one in the page
            assert sorted(round(m) for m in margins)[:2] == [0, 0] and plan.frame["corners"] == [tab_corner]
        else:  # split: runs off three edges, square corners
            assert sum(round(m) == 0 for m in margins) == 3 and plan.frame["corners"] == []
        assert plan.frame["radius"] == pd._RADIUS[shape]


def test_a_wide_panel_sets_its_text_in_two_columns_and_leaves_out_the_contact_line_first():
    plan = pd.plan_design(TEXT, pd.Design("bottom", "white", "split"), brand_file_link="logo.png")
    title, = _texts(plan, "title")
    points, = _texts(plan, "points")
    logo, = [layer for layer in plan.layers if layer["type"] == "logo"]
    assert logo["x"] < title["x"] + 0.01 and title["x"] + title["width"] < points["x"]  # headline left, points right
    assert plan.left_out[:1] == ["the contact line"]
    assert all(item in ("the contact line", "the subheadline") for item in plan.left_out)


def test_a_long_label_in_a_full_left_column_is_left_out_not_the_points():
    text = pd.post_text(ONE_PAGER, "A Much Longer Headline That Runs Over Several Lines In This Column: And More "
                                   "Words After It", "A LONG LABEL WITH MANY WORDS IN IT")
    plan = pd.plan_design(text, pd.Design("top", "indigo", "tab"), brand_file_link="logo.png")
    assert len(_texts(plan, "points")) == 1
    assert all(not item.startswith("the key point") for item in plan.left_out)


def test_an_absurd_headline_still_gives_an_image():
    plan = pd.plan_design(pd.post_text({**ONE_PAGER, "headline": "Word " * 200}), pd.Design("top", "glass", "card"))
    assert _texts(plan, "title") and plan.left_out[-1] == "(still too long)"
    _assert_text_off_the_picture(plan, (1024, 1024))


def test_the_logo_sits_on_a_white_plate_on_indigo_only():
    indigo = pd.plan_design(TEXT, pd.Design("left", "indigo", "tab"), brand_file_link="logo.png")
    white = pd.plan_design(TEXT, pd.Design("left", "white", "tab"), brand_file_link="logo.png")
    plate, = [layer for layer in indigo.layers if layer.get("name") == "Logo plate"]
    logo, = [layer for layer in indigo.layers if layer["type"] == "logo"]
    assert plate["color"] == st.WHITE and _overlap(_box(plate, (1024, 1024)), _box(logo, (1024, 1024)))
    assert not [layer for layer in white.layers if layer.get("name") == "Logo plate"]
    title, = _texts(indigo, "title")
    assert (title["color"], title["accent"]) == (st.WHITE, st.BLUE)


def test_a_partner_badge_sits_beside_the_logo_after_a_thin_line(tmp_path):
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (300, 100), (38, 51, 103, 255)).save(logo)
    badge = tmp_path / "badge.png"
    Image.new("RGBA", (200, 100), (0, 0, 0, 255)).save(badge)
    plan = pd.plan_design(TEXT, pd.Design("left", "white", "split"), brand_file_link="logo.png", logo_path=logo,
                          assets=[("badge.png", badge)])
    logo_layer, = [layer for layer in plan.layers if layer["type"] == "logo"]
    asset, = [layer for layer in plan.layers if layer["type"] == "asset"]
    divider, = [layer for layer in plan.layers if layer.get("name") == "Divider"]
    assert logo_layer["x"] + logo_layer["width"] < divider["x"] < asset["x"]


# ---- drawing ----------------------------------------------------------------------------------------------------

def test_a_solid_surface_fills_the_text_area_and_the_picture_shows_whole_in_its_frame():
    plan = pd.plan_design(TEXT, pd.Design("right", "indigo", "split"))
    image = _draw(plan, _png(size=plan.picture_size))
    x0, y0, x1, y1 = (round(v) for v in _frame(plan))
    assert image.getpixel((1020, 1020)) == INDIGO_RGB
    for xy in ((x0 + 2, y0 + 2), (x1 - 3, y1 - 3), ((x0 + x1) // 2, (y0 + y1) // 2)):
        assert image.getpixel(xy) == (200, 30, 30)  # the picture, untouched up to its frame's edge
    stripe, = [layer for layer in plan.layers if layer.get("name") == "Edge stripe"]
    assert image.getpixel((round((stripe["x"] + stripe["width"] / 2) * 1024), 512)) == (0x83, 0xC0, 0x41)


def test_a_card_frame_has_rounded_corners_on_the_page_colour():
    plan = pd.plan_design(TEXT, pd.Design("left", "cream", "card"))
    image = _draw(plan, _png(size=plan.picture_size))
    x0, y0, x1, y1 = (round(v) for v in _frame(plan))
    cream = (0xFF, 0xF9, 0xE9)
    assert image.getpixel((1020, 5)) == cream and image.getpixel((1020, 1020)) == cream  # the margin round it
    assert image.getpixel((x0 + 1, y0 + 1)) == cream  # the rounded top-left corner
    assert image.getpixel((x1 - 2, y0 + 1)) == (200, 30, 30)  # the square top-right corner


def test_a_glass_text_area_frosts_a_blur_of_the_picture_and_casts_nothing_on_it():
    plan = pd.plan_design(TEXT, pd.Design("left", "glass", "split"))
    image = _draw(plan, _png(size=plan.picture_size))
    frosted = image.getpixel((40, 1015))
    assert frosted != (200, 30, 30) and frosted[1] > 120  # washed with white
    x0, _, _, _ = _frame(plan)
    for y in (5, 512, 1015):  # no shadow on the picture beside the panel
        assert image.getpixel((round(x0) + 3, y)) == (200, 30, 30)


def test_a_picture_of_another_shape_is_shown_whole_not_cut():
    # green | red | blue in thirds, 3:1: trimmed to fill a portrait frame, only the red middle would show
    stripes = Image.new("RGB", (1536, 512), (0, 160, 0))
    stripes.paste((200, 30, 30), (512, 0, 1024, 512))
    stripes.paste((20, 40, 220), (1024, 0, 1536, 512))
    out = io.BytesIO()
    stripes.save(out, format="PNG")
    plan = pd.plan_design(TEXT, pd.Design("left", "white", "tab"))
    image = Image.open(io.BytesIO(pd.compose_background(out.getvalue(), plan))).convert("RGB")
    x0, y0, x1, y1 = (round(v) for v in _frame(plan))
    middle = (y0 + y1) // 2
    assert image.getpixel((x0 + 4, middle)) == (0, 160, 0) and image.getpixel((x1 - 5, middle)) == (20, 40, 220)
    assert image.getpixel((x0 + 4, y0 + 4)) != (0, 160, 0)  # above it a soft blur of itself, not a blank band


def test_the_headline_is_drawn_in_two_colours():
    plan = pd.plan_design(TEXT, pd.Design("left", "white", "split"))
    image = _draw(plan, _png(size=plan.picture_size))
    title, = _texts(plan, "title")
    x0, y0, x1, y1 = (round(v) for v in _box(title, (1024, 1024)))
    colors = {image.getpixel((x, y)) for x in range(x0, x1, 2) for y in range(y0, y1, 2)}
    assert (0x1D, 0x99, 0xD5) in colors and INDIGO_RGB in colors


def test_a_text_made_smaller_in_the_canvas_window_shrinks_inside_its_box():
    plan = pd.plan_design(TEXT, pd.Design("left", "white", "split"))
    points = dict(_texts(plan, "points")[0])
    points["height"] /= 3
    blank = _png((255, 255, 255))
    image = Image.open(io.BytesIO(render_layers(blank, [points], _no_resolve))).convert("L")
    x0, y0, x1, y1 = (round(v) for v in _box(points, (1024, 1024)))
    ink = image.point(lambda p: 255 if p < 250 else 0).getbbox()
    # (tall letters such as "l" reach 1-2 px above the capitals, which sit on the box's top edge)
    assert ink is not None and ink[1] >= y0 - 3 and ink[3] <= y1 + 2 and ink[2] <= x1 + 1


def test_saved_layers_with_missing_or_odd_values_still_draw():
    blank = _png((255, 255, 255))
    layers = [
        {"id": "a", "type": "shape", "x": 0.1, "y": 0.1, "width": 0.3, "height": 0.1, "color": None, "radius": None,
         "corners": None},
        {"id": "b", "type": "text", "style": "sub", "x": 0.1, "y": 0.5, "width": 0.5, "height": 0.1,
         "text": "Some text", "color": "not a colour", "accent": "nor this", "size": None},
        {"id": "c", "type": "text", "style": "unknown-style", "x": 0.1, "y": 0.7, "width": 0.5, "height": 0.1,
         "text": "Ignored"},
        {"id": "d", "type": "panel", "x": 0.6, "y": 0.6, "width": 0.3, "height": 0.3, "radius": None},
    ]
    image = Image.open(io.BytesIO(render_layers(blank, layers, _no_resolve))).convert("RGB")
    assert image.getpixel((round(0.2 * 1024), round(0.15 * 1024))) == INDIGO_RGB  # the default colour


def test_the_full_page_one_pager_styles_of_18_december_still_draw():
    blank = _png((255, 255, 255))
    for style in ("intro", "heading", "bullets", "body", "cta"):
        layer = {"id": style, "type": "text", "style": style, "x": 0.1, "y": 0.1, "width": 0.8, "height": 0.2,
                 "text": "Lead: some words", "color": "#000000", "size": 0.03}
        image = Image.open(io.BytesIO(render_layers(blank, [layer], _no_resolve))).convert("L")
        assert image.getbbox() is not None and image.point(lambda p: 255 if p < 128 else 0).getbbox() is not None


def test_a_label_in_capitals_is_letter_spaced():
    plain = st.measure("NOW AVAILABLE", "sub", 10_000, 20).width
    spaced = st.measure("NOW AVAILABLE", "label", 10_000, 20).width
    assert spaced > plain * 1.05


def test_the_canvas_window_keeps_every_layer_field():
    for design in (pd.Design("left", "indigo", "split"), pd.Design("top", "glass", "card")):
        for layer in pd.plan_design(TEXT, design, brand_file_link="logo.png").layers:
            kept = content_router.ImageLayerSpec(**layer).model_dump(exclude_none=True)
            assert kept == {k: v for k, v in layer.items() if v is not None}


# ---- the picture's brief ----------------------------------------------------------------------------------------

class _FakeResponses:
    def __init__(self):
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        item = SimpleNamespace(type="function_call", name="submit_image_brief",
                               arguments='{"image_brief": "A tablet showing a security dashboard."}')
        return SimpleNamespace(output=[item])


def _prompt_llm():
    llm = ipc.ImagePromptLLM(SimpleNamespace(endpoint="https://example.test", api_key="x", deployment="x"))
    fake = _FakeResponses()
    llm._client = SimpleNamespace(responses=fake)
    return llm, fake


def test_the_brief_asks_for_a_picture_in_its_frames_shape_and_no_text():
    llm, fake = _prompt_llm()
    direction = {"eye_catcher_needed": True, "eye_catcher_text": "NOW LIVE",
                 "primary_visual": "A Power Pages admin screen listing a flagged page", "avoid": ["faces"]}
    plan = pd.plan_design(TEXT, pd.Design("right", "white", "card"))
    brief = llm.write_brief(industry="IT", platform="LinkedIn", topic_name="Phishing detection", caption="c",
                            visual_direction=direction, picture_size=plan.picture_size)
    assert brief == "A tablet showing a security dashboard."
    prompt = fake.calls[0]["instructions"]
    assert "a portrait picture (about 2:3)" in prompt and "never covers the picture" in prompt
    assert "A Power Pages admin screen listing a flagged page" in prompt and "faces" in prompt
    assert "no words, letters" in prompt and "no human face" in prompt.lower()
    assert "NOW LIVE" not in prompt  # the code draws it as the label


@pytest.mark.parametrize("size, expected", [
    ((1024, 1536), "a portrait picture (about 2:3)"), ((1536, 1024), "a landscape picture (about 3:2)"),
    ((1024, 1024), "a square picture"), (None, "a square picture"),
])
def test_the_pictures_shape_is_put_in_words(size, expected):
    rule = ipc.picture_rule(size)
    assert expected in rule and "away from all four edges" in rule


# ---- the endpoint path ------------------------------------------------------------------------------------------

@pytest.fixture
def image_models(monkeypatch):
    """Fake Image Prompt agent and image model; saved images kept in memory."""
    asked, saved = [], {}
    config = SimpleNamespace(image_size="1024x1024", refused=set(), sizes=[])

    class FakePrompt:
        def __init__(self, cfg):
            pass

        def write_brief(self, **kwargs):
            asked.append(kwargs)
            return "brief"

    class FakeVisual:
        def __init__(self, cfg):
            pass

        def generate_image(self, brief, size=None):
            config.sizes.append(size)
            if (size or config.image_size) in config.refused:
                raise content_router.VisualAgentError(f"size {size} is not supported")
            width, height = (int(v) for v in (size or config.image_size).split("x"))
            return _png((10, 120, 200), (width, height))

    def save(data: bytes) -> str:
        name = f"img{len(saved)}.png"
        saved[name] = data
        return name

    monkeypatch.setattr(content_router, "ImagePromptLLM", FakePrompt)
    monkeypatch.setattr(content_router, "VisualAgent", FakeVisual)
    monkeypatch.setattr(content_router, "load_image_prompt_config", lambda: SimpleNamespace(azure=None))
    monkeypatch.setattr(content_router, "load_visual_config", lambda: config)
    monkeypatch.setattr(content_router, "save_generated_image", save)
    monkeypatch.setattr(content_router, "resolve_asset_path", _no_resolve)
    return asked, saved, config


def _generate(graphic, used_designs=None, direction=None,
              image_text="Phishing Detection for Power Pages: Edited by Hand\nA new subheadline."):
    return content_router._generate_image_for_post(
        industry_name="IT", platform_name="LinkedIn", topic_name="Phishing detection", caption="c", short_brief="b",
        hashtags=["#PowerPages"], image_text=image_text, brand_name="DynaTech Systems", brand_file_link=None,
        other_assets=[], visual_direction=direction, graphic=graphic, used_designs=used_designs,
    )


def test_a_version_gets_its_picture_in_a_frame_beside_the_text_in_a_new_design(image_models):
    asked, saved, config = image_models
    everything_but_one = [d.key for d in pd.DESIGNS if d.key != "top-cream-card"]
    direction = {"eye_catcher_needed": True, "eye_catcher_text": "NOW AVAILABLE"}
    brief, background, layers, image = _generate(ONE_PAGER, everything_but_one, direction)
    assert brief == "brief"
    panel, = [layer for layer in layers if layer.get("design")]
    assert panel["design"] == "top-cream-card"
    # the picture is asked for in the shape of its frame below the text: landscape
    assert asked[0]["picture_size"] == (1536, 1024) and asked[0]["visual_direction"] == direction
    assert config.sizes == ["1536x1024"]
    page = Image.open(io.BytesIO(saved[background])).convert("RGB")
    assert page.size == (1024, 1024)
    assert page.getpixel((5, 5)) == (0xFF, 0xF9, 0xE9)  # the cream page
    assert page.getpixel((512, 700)) == (10, 120, 200)  # the picture in its frame
    assert Image.open(io.BytesIO(saved[image])).size == (1024, 1024)
    title = next(layer for layer in layers if layer.get("style") == "title")
    assert title["text"] == "Phishing Detection for Power Pages\nEdited by Hand"  # image_text wins over the graphic
    label = next(layer for layer in layers if layer.get("style") == "label")
    assert label["text"] == "NOW AVAILABLE"


def test_a_picture_size_the_deployment_refuses_is_made_in_the_configured_size(image_models):
    _, saved, config = image_models
    config.refused = {"1536x1024", "1024x1536"}
    _, background, layers, image = _generate(ONE_PAGER, [d.key for d in pd.DESIGNS if d.key != "left-white-tab"])
    assert config.sizes == ["1024x1536", None]
    page = Image.open(io.BytesIO(saved[background])).convert("RGB")
    panel, = [layer for layer in layers if layer.get("design")]
    assert panel["design"] == "left-white-tab" and page.getpixel((800, 512)) == (10, 120, 200)
    assert Image.open(io.BytesIO(saved[image])).size == (1024, 1024)


def test_a_failing_image_model_is_a_502(image_models):
    _, saved, config = image_models
    config.refused = {"1536x1024", "1024x1536", "1024x1024"}
    with pytest.raises(content_router.HTTPException) as caught:
        _generate(ONE_PAGER)
    assert caught.value.status_code == 502 and not saved


def test_any_layout_gets_a_design_on_a_page_of_the_configured_size(image_models):
    _, saved, config = image_models
    config.image_size = "1024x1536"
    _, background, layers, image = _generate({"slides": [{"title": "Faster onboarding", "body": "x"}]})
    assert Image.open(io.BytesIO(saved[image])).size == (1024, 1536)
    assert Image.open(io.BytesIO(saved[background])).size == (1024, 1536)
    assert next(layer for layer in layers if layer.get("style") == "points")["text"] == "Faster onboarding"


def test_the_posts_designs_are_read_from_its_images_layers():
    rows = [([{"type": "shape", "design": "left-white-tab"}, {"type": "text"}],), (None,), ([],),
            ([{"type": "panel", "design": "top-glass-card"}, "odd", {"design": 3}],)]

    class FakeQuery:
        def filter(self, *args):
            return self

        def all(self):
            return rows

    session = SimpleNamespace(query=lambda *args: FakeQuery())
    assert content_router._designs_in_use(session, 7) == ["left-white-tab", "top-glass-card"]
