"""The one-pager page (visual_agent/one_pager.py): Marketing's one-pager structure on a 1080 x 1350 page."""
from __future__ import annotations

import copy
import io
import random

import pytest
from PIL import Image

from tests.test_content_one_pager import GRAPHIC as CONTENT_GRAPHIC
from visual_agent import icons
from visual_agent import one_pager as op
from visual_agent import styled_text as st
from visual_agent.compositor import render_layers

SIZE = op.ONE_PAGER_SIZE
# These tests count a 4 + 4 page (a thin source's one-pager); the Content tests' graphic has 5 + 5 items.
GRAPHIC = copy.deepcopy(CONTENT_GRAPHIC)
for _section in GRAPHIC["sections"]:
    _section["bullets"] = _section["bullets"][:4]


def _png(color=(200, 30, 30), size=(1536, 1024)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="PNG")
    return out.getvalue()


def _box(layer) -> tuple[float, float, float, float]:
    return layer["x"] * SIZE[0], layer["y"] * SIZE[1], layer["width"] * SIZE[0], layer["height"] * SIZE[1]


def _overlap(a, b) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def _frame(plan) -> tuple[float, float, float, float]:
    f = plan.frame
    return f["x"] * SIZE[0], f["y"] * SIZE[1], f["width"] * SIZE[0], f["height"] * SIZE[1]


def _texts(plan, style=None):
    return [layer for layer in plan.layers if layer["type"] == "text" and (style is None or layer["style"] == style)]


def _plan(graphic=GRAPHIC, label="", theme="blue", **kwargs):
    return op.plan_one_pager(op.one_pager_text(graphic, "", label), op.THEMES[theme], **kwargs)


def _logo(tmp_path):
    path = tmp_path / "logo.png"
    Image.new("RGBA", (1027, 102), (38, 51, 103, 255)).save(path)
    return path


# --- Which versions get the page -------------------------------------------------------------------------------------

def test_only_the_guidelines_structure_gets_the_new_page():
    assert op.is_guidelines_one_pager(GRAPHIC)
    no_intro = {**GRAPHIC, "intro": ""}
    four_sections = {**GRAPHIC, "sections": GRAPHIC["sections"] * 2}
    thin = copy.deepcopy(GRAPHIC)
    thin["sections"][1]["bullets"] = thin["sections"][1]["bullets"][:2]
    old = {"headline": "x", "sections": [{"title": "Overview", "body": "Some text.", "bullets": []},
                                          {"title": "Key Capabilities", "bullets": ["a", "b", "c"]}]}
    for graphic in (no_intro, four_sections, thin, old, {}, None):
        assert not op.is_guidelines_one_pager(graphic)


def test_the_title_and_subtitle_come_from_image_text_and_the_rest_from_the_graphic():
    words = op.one_pager_text(GRAPHIC, "Edited Title\nEdited subtitle", "NEW")
    assert (words.headline, words.subheadline, words.label) == ("Edited Title", "Edited subtitle", "NEW")
    assert words.intro == " ".join(GRAPHIC["intro"].split())
    assert [s.title for s in words.sections] == [s["title"] for s in GRAPHIC["sections"]]
    assert words.sections[0].items == tuple(GRAPHIC["sections"][0]["bullets"])


# --- Themes ----------------------------------------------------------------------------------------------------------

def test_a_new_image_gets_a_theme_the_posts_other_images_do_not_use():
    rng = random.Random(3)
    assert op.choose_theme(["one_pager-blue", "one_pager-violet", "left-white-tab"], rng).key == "indigo"
    keys = {op.choose_theme(["one_pager-blue"], random.Random(seed)).key for seed in range(20)}
    assert keys == {"violet", "indigo"}
    assert op.choose_theme([None, 7, "one_pager-nope"], rng).key in op.THEMES


def test_the_plan_keeps_its_theme_on_one_layer():
    plan = _plan(theme="violet")
    assert [layer.get("design") for layer in plan.layers if layer.get("design")] == ["one_pager-violet"]


# --- The top of the page ---------------------------------------------------------------------------------------------

def test_the_logo_label_title_and_subtitle_sit_left_of_the_hero_in_that_order(tmp_path):
    plan = _plan(label="PUBLIC PREVIEW", brand_file_link="logo.png", logo_path=_logo(tmp_path))
    assert plan.size == SIZE and plan.scale >= 1.0 and plan.left_out == []  # short content: text at 1.0 or more
    logo = next(layer for layer in plan.layers if layer["type"] == "logo")
    label, title, sub = _texts(plan, "label")[0], _texts(plan, "title")[0], _texts(plan, "sub")[0]
    lx, ly, lw, lh = _box(logo)
    assert lx == pytest.approx(44, abs=1) and ly == pytest.approx(44, abs=1) and 300 <= lw <= 401
    tops = [_box(layer)[1] for layer in (logo, label, title, sub)]
    assert tops == sorted(tops)
    hero = _frame(plan)
    assert hero[0] + hero[2] == pytest.approx(SIZE[0] - 44, abs=1) and hero[1] == pytest.approx(44, abs=1)
    for layer in plan.layers:
        assert not _overlap(_box(layer), hero), layer.get("style") or layer.get("name") or layer["type"]


@pytest.mark.parametrize("headline, expected", [
    ("Monitor Power Pages Server Activity", ["Power Pages"]),
    ("Predictive Maintenance with Dynamics 365", ["Dynamics 365"]),
    ("Dynamics 365 Field Service Gets Smarter", ["Dynamics 365 Field Service"]),
    ("Microsoft Fabric 2026 Highlights", ["Microsoft Fabric"]),
    ("Application Insights for Power Pages (Preview)", ["Application Insights", "Power Pages"]),
    ("Faster Close for Finance Teams", []),  # a plain word from the product list is not coloured
    ("Phishing Detection: Safer Sites", []),
])
def test_the_products_a_title_names_are_found(headline, expected):
    assert op.product_highlights(headline) == expected


def test_the_versions_own_product_name_is_coloured_too():
    assert op.product_highlights("Smarter Case Enrichment Simulation", "Case Enrichment") == ["Case Enrichment"]
    assert op.product_highlights("Smarter Cases", "Dynamics 365 Customer Service") == []


def test_a_title_naming_a_product_has_it_in_blue_and_one_without_is_split_in_two_colours():
    named = _texts(_plan({**GRAPHIC, "headline": "Phishing Detection for Power Pages"}), "title")[0]
    assert named["text"] == "Phishing Detection for Power Pages" and named["highlight"] == ["Power Pages"]
    plain = _texts(_plan({**GRAPHIC, "headline": "Phishing Detection: Safer Sites"}), "title")[0]
    assert plain["text"] == "Phishing Detection\nSafer Sites" and "highlight" not in plain
    assert plain["accent"] == st.BLUE


def test_highlighted_words_are_drawn_in_the_accent_colour():
    def colours(layer):
        img = Image.new("RGB", (800, 200), "white")
        st.render_styled_text(img, layer)
        return {img.getpixel((x, y)) for x in range(0, 800, 2) for y in range(0, 200, 2)}

    layer = {"type": "text", "style": "title", "x": 0, "y": 0, "width": 1, "height": 1, "size": 0.3,
             "text": "Monitor Power Pages", "color": st.INDIGO, "accent": st.BLUE}
    plain = colours(layer)
    lit = colours({**layer, "highlight": ["power pages"]})
    assert (29, 153, 213) not in plain and (29, 153, 213) in lit and (38, 51, 103) in lit


def test_the_subtitle_sits_on_a_white_pill():
    plan = _plan()
    pill = next(layer for layer in plan.layers if layer.get("name") == "Subtitle pill")
    assert pill["color"] == st.WHITE and set(pill["corners"]) == set(op.ALL_CORNERS)
    sub = _texts(plan, "sub")[0]
    px, py, pw, ph = _box(pill)
    sx, sy, sw, sh = _box(sub)
    assert px < sx and sx + sw < px + pw + 1 and py < sy and sy + sh < py + ph + 2


@pytest.mark.parametrize("headline", ["Short", "Phishing Detection for Power Pages",
                                      "A Very Long Title That Runs On and On About Everything New This Month"])
def test_the_hero_is_a_shape_its_picture_fills_with_little_cut_off(headline):
    plan = _plan({**GRAPHIC, "headline": headline})
    _, _, w, h = _frame(plan)
    asked = plan.picture_size[0] / plan.picture_size[1]
    assert asked in (1.0, 1.5)
    assert 1 - min((w / h) / asked, asked / (w / h)) <= 0.1 + 1e-6


def test_a_long_title_wraps_inside_its_column():
    long = {**GRAPHIC, "headline": "Monitor Power Pages Server Activity With Application Insights Today"}
    plan = _plan(long)
    title = _texts(plan, "title")[0]
    hero = _frame(plan)
    assert _box(title)[0] + _box(title)[2] < hero[0]
    assert st.measure(title["text"], "title", int(_box(title)[2]), round(title["size"] * SIZE[1])).lines >= 2


# --- The background --------------------------------------------------------------------------------------------------

def test_the_background_is_a_soft_tint_with_the_picture_in_its_rounded_frame():
    plan = _plan()
    page = Image.open(io.BytesIO(op.compose_one_pager_background(_png(), plan))).convert("RGB")
    assert page.size == SIZE
    x, y, w, h = (round(v) for v in _frame(plan))
    assert page.getpixel((x + w // 2, y + h // 2)) == (200, 30, 30)
    assert page.getpixel((x + 1, y + 1)) != (200, 30, 30)  # a rounded corner
    assert min(page.getpixel((2, 2))) >= 250  # white at the top left
    assert page.getpixel((SIZE[0] - 3, SIZE[1] - 3)) != page.getpixel((2, 2))  # the theme's tint at the bottom right


def test_the_page_draws():
    plan = _plan(label="NEW")
    background = op.compose_one_pager_background(_png(), plan)
    drawn = Image.open(io.BytesIO(render_layers(background, plan.layers, lambda link: link))).convert("RGB")
    title = _texts(plan, "title")[0]
    x, y, w, h = (round(v) for v in _box(title))
    colours = {drawn.getpixel((i, j)) for i in range(x, x + w, 3) for j in range(y, y + h, 3)}
    assert any(abs(c[0] - 38) < 30 and abs(c[2] - 103) < 30 for c in colours)  # Indigo letters


def test_the_gradient_runs_from_its_first_colour_top_left_to_its_second_bottom_right():
    img = st.gradient((200, 100), "#000000", "#FFFFFF")
    assert img.getpixel((0, 0))[0] < 10 and img.getpixel((199, 99))[0] > 245
    assert 100 < img.getpixel((100, 50))[0] < 155
    assert st.gradient((4, 4), "#263367", "#263367").getpixel((3, 3)) == (38, 51, 103)


# --- The Introduction ------------------------------------------------------------------------------------------------

def test_the_introduction_is_white_text_on_a_full_width_card_under_the_top():
    plan = _plan(theme="violet")
    card = next(layer for layer in plan.layers if layer.get("name") == "Introduction card")
    intro = _texts(plan, "lead_in")[0]
    assert intro["text"] == " ".join(GRAPHIC["intro"].split()) and intro["color"] == st.WHITE
    cx, cy, cw, ch = _box(card)
    assert cx == pytest.approx(44, abs=1) and cw == pytest.approx(SIZE[0] - 88, abs=1)
    assert (card["color"], card["color_to"]) == (op.THEMES["violet"].start, op.THEMES["violet"].end)
    hero = _frame(plan)
    top = [t for t in _texts(plan) if t["style"] in ("label", "title", "sub")]
    assert cy > hero[1] + hero[3] and all(cy > _box(t)[1] + _box(t)[3] for t in top)
    ix, iy, iw, ih = _box(intro)
    assert cx < ix and ix + iw < cx + cw and cy < iy and iy + ih < cy + ch + 2


def test_a_shape_with_a_second_colour_fades_from_one_to_the_other():
    layer = {"type": "shape", "x": 0.1, "y": 0.1, "width": 0.8, "height": 0.8, "color": "#000000",
             "color_to": "#FFFFFF", "corners": []}
    img = Image.open(io.BytesIO(render_layers(_png((255, 0, 0), (200, 200)), [layer], lambda link: link)))
    assert img.getpixel((21, 21))[0] < 20 and img.getpixel((178, 178))[0] > 235
    assert img.getpixel((5, 5)) == (255, 0, 0)


@pytest.mark.parametrize("theme", sorted(op.THEMES))
def test_white_text_reads_on_every_theme_colour(theme):
    def luminance(hex_colour):
        channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    t = op.THEMES[theme]
    for colour in (t.start, t.end, t.accent, t.deep):
        assert 1.05 / (luminance(colour) + 0.05) >= 4.5, colour
    for colour in (t.start, t.deep):  # Section 2's Green checks: 3:1 or more for icons
        assert (luminance(st.GREEN) + 0.05) / (luminance(colour) + 0.05) >= 3, colour


# --- Section 1 -------------------------------------------------------------------------------------------------------

def _named(plan, prefix):
    return [layer for layer in plan.layers if str(layer.get("name") or "").startswith(prefix)]


def _with_items(count, index=0):
    graphic = copy.deepcopy(GRAPHIC)
    items = [f"Point {i}: A short line that explains point number {i} here." for i in range(1, count + 1)]
    graphic["sections"][index]["bullets"] = items
    return graphic


def test_section_1_is_a_white_card_under_the_introduction_with_its_heading_on_a_pill_across_its_top_edge():
    plan = _plan(theme="violet")
    card = _named(plan, "Section 1 card")[0]
    pill = _named(plan, "Section 1 heading")[0]
    heading = next(t for t in _texts(plan, "pill"))
    intro_card = _named(plan, "Introduction card")[0]
    cx, cy, cw, ch = _box(card)
    px, py, pw, ph = _box(pill)
    assert card["color"] == st.WHITE and card["outline"] == op.THEMES["violet"].edge
    assert cy > _box(intro_card)[1] + _box(intro_card)[3] and cw == pytest.approx(SIZE[0] - 88, abs=1)
    assert pill["color"] == op.THEMES["violet"].accent and heading["text"] == GRAPHIC["sections"][0]["title"]
    assert py < cy < py + ph and px + pw / 2 == pytest.approx(cx + cw / 2, abs=1.5)  # across the top edge, centred


def test_each_item_is_its_short_title_and_its_line_beside_an_icon_tile_inside_the_card():
    plan = _plan()
    items = _texts(plan, "item")
    assert [t["text"] for t in items] == ["Fake login pages\nPhishing pages can hide on public portals.",
                                          "Late detection\nWaiting for outside reports leaves sites exposed.",
                                          "Slow response\nAdmins need clear alerts to act quickly.",
                                          "Sites flagged by mistake\nA legitimate site needs a quick way back."]
    assert all(t["accent"] == st.INDIGO and t["color"] == st.INK for t in items)
    tiles = _named(plan, "Section 1 icon tile")
    card = _box(_named(plan, "Section 1 card")[0])
    assert len(tiles) == 4
    boxes = [_box(t) for t in items] + [_box(t) for t in tiles]
    for b in boxes:
        assert card[0] < b[0] and b[0] + b[2] < card[0] + card[2] and card[1] < b[1] and b[1] + b[3] < card[1] + card[3]
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not _overlap(a, b)
    for tile, item in zip(tiles, items):
        assert _box(tile)[0] + _box(tile)[2] < _box(item)[0]  # the tile left of its text


@pytest.mark.parametrize("count, rows", [(3, [3]), (4, [2, 2]), (5, [3, 2]), (6, [3, 3])])
def test_the_items_sit_in_a_grid_of_two_or_three_columns_with_a_short_last_row_centred(count, rows):
    plan = _plan(_with_items(count))
    tiles = [_box(t) for t in _named(plan, "Section 1 icon tile")]
    assert len(tiles) == count
    by_row: dict[float, list] = {}
    for t in tiles:
        by_row.setdefault(round(t[1]), []).append(t)
    assert [len(by_row[y]) for y in sorted(by_row)] == rows
    card = _box(_named(plan, "Section 1 card")[0])
    for row in by_row.values():
        cells = sorted(row)
        left = cells[0][0] - card[0]
        right = card[0] + card[2] - (cells[-1][0] + (cells[1][0] - cells[0][0] if len(cells) > 1 else 0))
        if len(row) < max(rows):  # a short row is centred
            full = sorted(by_row[min(by_row)])
            step = full[1][0] - full[0][0]
            assert cells[0][0] - full[0][0] == pytest.approx(step * (len(full) - len(row)) / 2, abs=1.5)
        assert left > 0 and right > 0


def test_an_item_without_a_short_title_is_one_paragraph():
    graphic = copy.deepcopy(GRAPHIC)
    graphic["sections"][0]["bullets"][0] = "Phishing pages can hide on public portals"
    plan = _plan(graphic)
    assert _texts(plan, "item")[0]["text"] == "Phishing pages can hide on public portals"


def test_a_shape_with_an_outline_has_a_thin_line_along_its_inside_edge():
    layer = {"type": "shape", "x": 0.1, "y": 0.1, "width": 0.8, "height": 0.8, "color": "#FFFFFF",
             "outline": "#FF0000", "corners": []}
    img = Image.open(io.BytesIO(render_layers(_png((0, 0, 255), (500, 500)), [layer], lambda link: link)))
    assert img.getpixel((250, 50)) == (255, 0, 0)  # the top edge
    assert img.getpixel((250, 250)) == (255, 255, 255)  # inside
    assert img.getpixel((250, 45)) == (0, 0, 255)  # outside


# --- Icons -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", icons.ICON_NAMES)
def test_every_icon_draws_inside_its_box(name):
    image = Image.new("RGBA", (100, 100), (255, 255, 255, 255))
    icons.render_icon(image, {"x": 0.2, "y": 0.2, "width": 0.6, "height": 0.6, "icon": name, "color": "#FF0000"})
    ink = Image.eval(image.convert("L"), lambda v: 255 - v).getbbox()
    assert ink is not None, name
    assert ink[0] >= 20 and ink[1] >= 20 and ink[2] <= 80 and ink[3] <= 80


def test_every_path_command_is_read():
    absolute = icons.subpaths("M2 2L4 2H6V4C6 5 7 6 8 6S10 7 10 8Q11 9 12 9T14 10A2 2 0 0 1 16 12Z")
    relative = icons.subpaths("m2 2l2 0h2v2c0 1 1 2 2 2s2 1 2 2q1 1 2 1t2 1a2 2 0 0 1 2 2z")
    assert len(absolute) == len(relative) == 1
    for path in (absolute[0], relative[0]):
        for point in [(2, 2), (4, 2), (6, 2), (6, 4), (8, 6), (10, 8), (12, 9), (14, 10), (16, 12)]:
            assert min(abs(px - point[0]) + abs(py - point[1]) for px, py in path) < 1e-6, point
        assert path[-1] == (2, 2)  # Z closes the subpath


def test_an_arc_bends_the_way_its_sweep_flag_says():
    over_the_top = icons.subpaths("M0 12A12 12 0 0 1 24 12")[0]
    under = icons.subpaths("M0 12A12 12 0 0 0 24 12")[0]
    assert min(y for _, y in over_the_top) == pytest.approx(0, abs=0.1)
    assert max(y for _, y in under) == pytest.approx(24, abs=0.1)
    assert all(abs(((x - 12) ** 2 + (y - 12) ** 2) ** 0.5 - 12) < 1e-6 for x, y in over_the_top)


def test_arc_flags_written_together_read_the_same_as_apart():
    assert icons.subpaths("M4 4a2 2 0 011 1") == icons.subpaths("M4 4a2 2 0 0 1 1 1")
    assert icons.subpaths("M4 4a2 2 0 01.5 .5") == icons.subpaths("M4 4a2 2 0 0 1 .5 .5")


def test_a_moveto_with_more_pairs_draws_lines_and_a_new_moveto_starts_a_new_subpath():
    assert icons.subpaths("M1 1 2 2 3 1M5 5l1 0") == [[(1, 1), (2, 2), (3, 1)], [(5, 5), (6, 5)]]


@pytest.mark.parametrize("bad", ["1 2", "M1 1 L", "M1 1 Lx 2", "M1 1 Z 3 4", "M1 1 K2 2"])
def test_broken_path_data_is_an_error(bad):
    with pytest.raises(ValueError):
        icons.subpaths(bad)


def test_an_icon_layer_with_broken_or_missing_paths_draws_what_it_can():
    image = Image.new("RGBA", (100, 100), (255, 255, 255, 255))
    layer = {"x": 0, "y": 0, "width": 1, "height": 1, "color": "not a colour", "paths": ["M1 1 L", "M2 12h20"]}
    icons.render_icon(image, layer)  # the broken path is skipped; an unreadable colour is Indigo
    assert image.getpixel((50, 50))[:3] == (38, 51, 103)
    icons.render_icon(image, {"x": 0, "y": 0, "width": 1, "height": 1, "icon": "no-such-icon"})  # nothing to draw


def test_the_content_agents_picks_are_kept_when_they_are_in_the_set_and_not_used_twice():
    items = ["Phishing: Fake pages", "Delays: Slow loads", "Costs: Rising spend", "Other: Something else"]
    assert icons.pick_icons(items, ["lock", "lock", "made-up", "circle-check"]) == \
        ["lock", "clock", "currency-dollar", "bulb"]


def test_items_without_a_pick_get_an_icon_from_their_words_and_never_the_same_one_twice():
    picks = icons.pick_icons(["Late detection: Sites stay exposed.", "Slow response: Admins wait.",
                              "Data errors: Records go missing.", "Budget: Costs climb.", "Something", "Else"])
    assert picks[:4] == ["clock", "users", "alert-triangle", "currency-dollar"]  # "Slow": clock is taken
    assert len(set(picks)) == len(picks) and all(p in icons.ICON_NAMES for p in picks)
    assert icons.CHECK not in picks  # Section 2's mark


def _section_1_icons(plan):
    return [layer for layer in plan.layers if layer["type"] == "icon" and layer["icon"] != icons.CHECK]


def test_each_section_1_item_has_an_icon_in_the_theme_colour_centred_in_its_tile():
    graphic = copy.deepcopy(GRAPHIC)
    graphic["sections"][0]["icons"] = ["lock", "hourglass"]
    plan = _plan(graphic, theme="violet")
    tiles = _named(plan, "Section 1 icon tile")
    marks = _section_1_icons(plan)
    assert [m["icon"] for m in marks] == ["lock", "hourglass", "clock", "alert-triangle"]
    for tile, mark in zip(tiles, marks):
        assert mark["color"] == op.THEMES["violet"].accent and mark["paths"] == icons.paths(mark["icon"])
        tx, ty, tw, th = _box(tile)
        mx, my, mw, mh = _box(mark)
        assert mw == pytest.approx(tw * 0.56, abs=0.5) and mw == pytest.approx(mh, abs=0.5)
        assert mx + mw / 2 == pytest.approx(tx + tw / 2, abs=0.5) and my + mh / 2 == pytest.approx(ty + th / 2, abs=0.5)
    order = [layer["type"] for layer in plan.layers]
    assert max(i for i, t in enumerate(order) if t == "shape") < min(i for i, t in enumerate(order) if t == "icon")


def test_the_icons_are_drawn_on_the_page():
    plan = _plan()
    page = Image.open(io.BytesIO(render_layers(op.compose_one_pager_background(_png(), plan), plan.layers,
                                               lambda link: link)))
    accent = Image.new("RGB", (1, 1), op.THEMES["blue"].accent).getpixel((0, 0))
    for mark in _section_1_icons(plan):
        x, y, w, h = (round(v) for v in _box(mark))
        colours = page.crop((x, y, x + w, y + h)).getcolors(w * h)
        assert any(sum(abs(a - b) for a, b in zip(colour, accent)) < 30 for _, colour in colours), mark["icon"]


# --- Section 2 -------------------------------------------------------------------------------------------------------

def _checks(plan):
    return [layer for layer in plan.layers if layer["type"] == "icon" and layer["icon"] == icons.CHECK]


def test_section_2_is_a_card_under_section_1_in_the_themes_colours_with_a_white_heading_over_a_green_bar():
    plan = _plan(theme="violet")
    card = _named(plan, "Section 2 card")[0]
    bar = _named(plan, "Section 2 bar")[0]
    heading = _texts(plan, "section")[0]
    cx, cy, cw, ch = _box(card)
    above = _box(_named(plan, "Section 1 card")[0])
    assert cy > above[1] + above[3] and cw == pytest.approx(SIZE[0] - 88, abs=1)
    assert card["color"] == op.THEMES["violet"].start and card["color_to"] == op.THEMES["violet"].deep
    assert heading["text"] == GRAPHIC["sections"][1]["title"] and heading["color"] == st.WHITE
    hx, hy, hw, hh = _box(heading)
    bx, by, bw, bh = _box(bar)
    assert bar["color"] == st.GREEN and bx == pytest.approx(hx, abs=1) and hy + hh - 8 < by and bw < 80
    assert cx < hx and cy < hy and by + bh < min(_box(t)[1] for t in _texts(plan, "benefit"))


def test_each_section_2_item_is_its_bold_label_and_line_beside_a_green_check_in_two_columns():
    plan = _plan()
    texts = _texts(plan, "benefit")
    checks = _checks(plan)
    assert [t["text"] for t in texts] == GRAPHIC["sections"][1]["bullets"]
    assert all(t["color"] == st.WHITE for t in texts) and all(c["color"] == st.GREEN for c in checks)
    assert len(checks) == len(texts) == 4
    card = _box(_named(plan, "Section 2 card")[0])
    boxes = [_box(t) for t in texts] + [_box(c) for c in checks]
    for b in boxes:
        assert card[0] < b[0] and b[0] + b[2] < card[0] + card[2] and card[1] < b[1] and b[1] + b[3] < card[1] + card[3]
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not _overlap(a, b)
    size = round(texts[0]["size"] * SIZE[1])
    cap = st.cap_height("benefit", size)
    for text, check in zip(texts, checks):
        tx, ty, tw, th = _box(text)
        kx, ky, kw, kh = _box(check)
        assert kx + kw < tx and ky + kh / 2 == pytest.approx(ty + cap / 2, abs=1)  # left of the first line, centred
    lefts = [_box(t)[0] for t in texts]
    tops = [_box(t)[1] for t in texts]
    assert lefts[0] == lefts[2] < lefts[1] == lefts[3]  # row by row: 1 2 / 3 4
    assert tops[0] == tops[1] < tops[2] == tops[3]


@pytest.mark.parametrize("count", [3, 5, 6])
def test_section_2_has_as_many_rows_as_two_columns_need(count):
    plan = _plan(_with_items(count, 1))
    tops = sorted({round(_box(t)[1]) for t in _texts(plan, "benefit")})
    assert len(_texts(plan, "benefit")) == count and len(tops) == (count + 1) // 2
    assert len({round(_box(t)[0]) for t in _texts(plan, "benefit")}) == 2


def test_section_2_without_a_heading_has_no_heading_or_bar():
    graphic = copy.deepcopy(GRAPHIC)
    graphic["sections"][1]["title"] = ""
    plan = _plan(graphic)
    assert not _texts(plan, "section") and not _named(plan, "Section 2 bar")
    assert len(_texts(plan, "benefit")) == 4


def test_a_benefits_label_is_bold_and_its_line_regular():
    font = str(st.cp.DEFAULT_FONT_PATH)
    words = st._paragraphs("Faster diagnosis: Compare request timing.", st._STYLES["benefit"], 20, font, st.WHITE,
                           None)[0]
    assert [w.face for w in words[:2]] == [st._face(font, 20, 700)] * 2
    assert all(w.face == st._face(font, 20, 400) for w in words[2:])
    plain = st._paragraphs("No label here", st._STYLES["benefit"], 20, font, st.WHITE, None)[0]
    assert all(w.face == st._face(font, 20, 400) for w in plain)


def test_section_2_is_drawn_on_the_page():
    plan = _plan()
    page = Image.open(io.BytesIO(render_layers(op.compose_one_pager_background(_png(), plan), plan.layers,
                                               lambda link: link)))
    green = Image.new("RGB", (1, 1), st.GREEN).getpixel((0, 0))
    for check in _checks(plan):
        x, y, w, h = (round(v) for v in _box(check))
        colours = page.crop((x, y, x + w, y + h)).getcolors(w * h)
        assert any(sum(abs(a - b) for a, b in zip(colour, green)) < 30 for _, colour in colours)


# --- The footer ------------------------------------------------------------------------------------------------------

def test_the_footer_is_a_white_card_under_section_2_with_a_pointed_next_step_block_on_its_left():
    plan = _plan(theme="violet")
    card = _box(_named(plan, "Footer card")[0])
    block_layer = _named(plan, "Next Step block")[0]
    block = _box(block_layer)
    above = _box(_named(plan, "Section 2 card")[0])
    assert card[1] > above[1] + above[3] and card[2] == pytest.approx(SIZE[0] - 88, abs=1)
    assert card[3] + card[1] <= SIZE[1] - 44 + 1  # inside the bottom margin
    assert _named(plan, "Footer card")[0]["color"] == st.WHITE
    assert block[0] == pytest.approx(card[0]) and block[1] == pytest.approx(card[1]) and block[3] == pytest.approx(card[3])
    assert block_layer["point"] == "right" and block_layer["corners"] == ["tl", "bl"]
    assert (block_layer["color"], block_layer["color_to"]) == (op.THEMES["violet"].start, op.THEMES["violet"].end)
    step = _texts(plan, "step")[0]
    sx, sy, sw, sh = _box(step)
    depth = block[3] * st.POINT_DEPTH
    assert step["text"] == "Next Step" and step["color"] == st.WHITE
    assert block[0] < sx and sx + sw <= block[0] + block[2] - depth and block[1] < sy and sy + sh < block[1] + block[3]


def test_the_call_to_action_and_the_website_sit_beside_the_block_centred_top_to_bottom():
    graphic = {**GRAPHIC, "contact": "dynatechconsultancy.com"}
    plan = _plan(graphic)
    card = _box(_named(plan, "Footer card")[0])
    block = _box(_named(plan, "Next Step block")[0])
    cta = _texts(plan, "footer")[0]
    web = _texts(plan, "website")[0]
    assert cta["text"] == GRAPHIC["cta_line"] and cta["color"] == st.INK
    assert web["text"] == "dynatechconsultancy.com" and web["color"] == st.BLUE
    c, w = _box(cta), _box(web)
    assert c[0] == w[0] > block[0] + block[2] and c[0] + c[2] < card[0] + card[2]
    assert c[1] + c[3] - 2 < w[1]
    top_room = c[1] - card[1]
    bottom_room = card[1] + card[3] - (w[1] + w[3])
    assert top_room == pytest.approx(bottom_room, abs=8)  # descenders reach into the lower room


def test_the_footer_has_the_website_when_the_version_has_no_contact_line_and_no_call_to_action():
    plan = _plan({**GRAPHIC, "cta_line": ""})
    assert not _texts(plan, "footer")
    assert [t["text"] for t in _texts(plan, "website")] == [op.WEBSITE]


def test_a_pointed_shape_comes_to_a_point_on_its_right_side():
    layer = {"type": "shape", "x": 0.1, "y": 0.2, "width": 0.6, "height": 0.4, "color": "#FF0000",
             "corners": ["tl", "bl"], "radius": 0.02, "point": "right"}
    img = Image.open(io.BytesIO(render_layers(_png((0, 0, 255), (500, 500)), [layer], lambda link: link)))
    depth = 200 * st.POINT_DEPTH  # the shape is 300 x 200 px
    assert img.getpixel((345, 200)) == (255, 0, 0)  # the tip's row, near the tip
    assert img.getpixel((345, 105)) == (0, 0, 255)  # beside the point, outside
    assert img.getpixel((round(350 - depth) - 3, 105)) == (255, 0, 0)  # the body's top-right corner is square
    assert img.getpixel((51, 101)) == (0, 0, 255)  # the top-left corner is rounded
    assert img.getpixel((200, 200)) == (255, 0, 0)


# --- Fitting ---------------------------------------------------------------------------------------------------------

def _named_box(plan, name):
    return _box(_named(plan, name)[0])


def _long(count, words, section=None, intro_words=0):
    graphic = copy.deepcopy(GRAPHIC)
    filler = " ".join(["telemetry"] * words)
    for index in ((0, 1) if section is None else (section,)):
        graphic["sections"][index]["bullets"] = [f"Point {i}: {filler} end." for i in range(1, count + 1)]
    if intro_words:
        graphic["intro"] = " ".join(["Visitors"] * intro_words) + "."
    return graphic


def _inside_page(plan):
    for layer in plan.layers:
        x, y, w, h = _box(layer)
        assert x >= -0.5 and y >= -0.5 and x + w <= SIZE[0] + 0.5 and y + h <= SIZE[1] + 0.5, layer


@pytest.mark.parametrize("count", [3, 4, 6])
def test_the_room_left_over_is_spread_evenly_and_the_footer_ends_on_the_bottom_margin(count):
    plan = _plan(_with_items(count, 0) if count != 4 else GRAPHIC)
    hero = _frame(plan)
    pill = _named_box(plan, "Subtitle pill")
    top_bottom = max(hero[1] + hero[3], pill[1] + pill[3])
    parts = [_named_box(plan, "Introduction card"),
             (_named_box(plan, "Section 1 heading")[1], _named_box(plan, "Section 1 card")),
             _named_box(plan, "Section 2 card"), _named_box(plan, "Footer card")]
    gaps, previous = [], top_bottom
    for part in parts:
        if isinstance(part[0], float) and len(part) == 2:
            top, box = part
        else:
            top, box = part[1], part
        gaps.append(top - previous)
        previous = box[1] + box[3]
    assert max(gaps) - min(gaps) < 2.5, gaps
    assert previous == pytest.approx(SIZE[1] - 44, abs=1)
    _inside_page(plan)


def test_short_content_gets_larger_text_and_long_content_smaller():
    short = _plan(_with_items(3, 0))
    long = _plan(_long(6, 14, intro_words=55))
    assert short.scale > 1.0 > long.scale >= op._SCALES[-1] and long.left_out == []
    _inside_page(long)
    texts = [_box(t) for t in _texts(long)]
    for i, a in enumerate(texts):
        for b in texts[i + 1:]:
            assert not _overlap(a, b)


def test_items_are_left_out_from_the_longer_section_down_to_three_when_nothing_else_fits():
    graphic = _long(6, 40, intro_words=60)
    plan = _plan(graphic)
    assert plan.scale < 1.0  # the largest size at which the rest fits
    kept = [len(_texts(plan, "item")), len(_texts(plan, "benefit"))]
    assert min(kept) >= 3 and plan.left_out
    assert all(entry.startswith(("Section 1, item", "Section 2, item")) for entry in plan.left_out)
    assert plan.left_out[0] == f'Section 2, item 6: "{graphic["sections"][1]["bullets"][5]}"'  # Section 2 first
    _inside_page(plan)
    page = render_layers(op.compose_one_pager_background(_png(), plan), plan.layers, lambda link: link)
    assert Image.open(io.BytesIO(page)).size == SIZE


def test_body_text_is_never_smaller_than_14_px():
    plan = _plan(_long(6, 40, intro_words=60))
    for layer in _texts(plan):
        if layer["style"] in ("lead_in", "item", "benefit", "footer", "website"):
            assert round(layer["size"] * SIZE[1]) >= 14, layer["style"]


def test_fewer_items_takes_the_last_item_of_the_longer_section_and_its_icon():
    text = op.OnePagerText(sections=(op.Section("One", ("a", "b", "c", "d", "e"), ("bolt", "clock", "lock", "key", "eye")),
                                     op.Section("Two", ("v", "w", "x", "y"))))
    steps = list(op._fewer_items(text))
    counts = [tuple(len(s.items) for s in t.sections) for t, _ in steps]
    assert counts == [(5, 4), (4, 4), (4, 3), (3, 3)]
    assert steps[1][0].sections[0].icons == ("bolt", "clock", "lock", "key")
    assert steps[-1][1] == ['Section 1, item 5: "e"', 'Section 2, item 4: "y"', 'Section 1, item 4: "d"']


def test_as_a_last_resort_the_parts_above_the_footer_are_cut_where_it_starts():
    plan = _plan(_long(3, 40, intro_words=400))
    assert plan.left_out[-1] == "(still too long at the smallest size)"
    footer = _named_box(plan, "Footer card")
    assert footer[1] + footer[3] == pytest.approx(SIZE[1] - 44, abs=1)
    _inside_page(plan)
    for layer in plan.layers:
        if layer.get("name") not in ("Footer card", "Next Step block") and layer["style" if layer["type"] == "text"
                                                                                  else "type"] not in ("step", "footer", "website"):
            x, y, w, h = _box(layer)
            assert y + h <= footer[1] + 0.5, layer.get("name") or layer.get("style")


def test_a_product_name_in_the_title_stays_on_one_line_when_it_fits():
    font = str(st.cp.DEFAULT_FONT_PATH)
    title = "Monitor Power Pages Server Activity"
    width = round(st._width("Monitor Power", st._face(font, 50, 700))) + 4  # "Power" fits beside "Monitor"
    plain, _ = st._layout(title, "title", width, 50, font)
    kept, _ = st._layout(title, "title", width, 50, font, highlight=("Power Pages",))
    assert any(w.text == "Power" for _, w in plain[0].words)  # without: "Monitor Power / Pages ..."
    assert any(w.text == "Power Pages" for line in kept for _, w in line.words)
    assert st.measure(title, "title", width, 50, highlight=("Power Pages",)).lines == len(kept)
    narrow = round(st._width("Power", st._face(font, 50, 700))) + 4  # too narrow for the name: split as before
    split, _ = st._layout(title, "title", narrow, 50, font, highlight=("Power Pages",))
    assert not any(w.text == "Power Pages" for line in split for _, w in line.words)


# --- Wiring: the app makes the page for a guidelines one-pager -------------------------------------------------------

from app.routers import content as content_router  # noqa: E402
from tests.test_post_design import image_models  # noqa: E402,F401  (the fake image models, a fixture)


OLD_ONE_PAGER = {**GRAPHIC, "intro": "", "sections": GRAPHIC["sections"] * 2}  # 18 Dec: four sections, no intro


def _make(graphic, layout="one_pager", used=None):
    return content_router._generate_image_for_post(
        industry_name="IT", platform_name="LinkedIn", topic_name="Phishing detection", caption="c", short_brief="b",
        hashtags=["#PowerPages"], image_text="", brand_name="DynaTech Systems", brand_file_link=None,
        other_assets=[], visual_direction={"eye_catcher_needed": True, "eye_catcher_text": "NOW AVAILABLE"},
        graphic=graphic, used_designs=used, layout=layout,
    )


def test_a_guidelines_one_pager_gets_the_one_pager_page_in_a_theme_the_post_does_not_use(image_models):
    asked, saved, config = image_models
    brief, background, layers, image = _make(GRAPHIC, used=["one_pager-blue", "one_pager-violet", "left-white-tab"])
    assert Image.open(io.BytesIO(saved[image])).size == SIZE and Image.open(io.BytesIO(saved[background])).size == SIZE
    designs = [layer["design"] for layer in layers if layer.get("design")]
    assert designs == ["one_pager-indigo"]
    plan = op.plan_one_pager(op.one_pager_text(GRAPHIC, "", "NOW AVAILABLE"), op.THEMES["indigo"])
    assert asked[0]["picture_size"] == plan.picture_size and config.sizes == ["%dx%d" % plan.picture_size]
    assert [layer["type"] for layer in layers].count("icon") == 8  # 4 Section 1 icons, 4 checks
    page = Image.open(io.BytesIO(saved[background])).convert("RGB")
    fx, fy, fw, fh = (plan.frame[k] * SIZE[i % 2] for i, k in enumerate(("x", "y", "width", "height")))
    assert page.getpixel((round(fx + fw / 2), round(fy + fh / 2))) == (10, 120, 200)  # the picture in the hero frame


def test_an_old_one_pager_or_another_layout_keeps_the_post_design(image_models):
    _, saved, config = image_models
    for graphic, layout in ((OLD_ONE_PAGER, "one_pager"), (GRAPHIC, "carousel"), (GRAPHIC, None)):
        _, _, layers, image = _make(graphic, layout)
        assert Image.open(io.BytesIO(saved[image])).size == (1024, 1024)
        assert not any(str(layer.get("design") or "").startswith("one_pager-") for layer in layers)


def test_a_hero_size_the_deployment_refuses_is_made_in_the_configured_size(image_models):
    _, saved, config = image_models
    config.refused = {"1536x1024"}
    _, background, _, image = _make(_with_items(3, 0))  # a short page: a 3:2 hero
    assert config.sizes == ["1536x1024", None]
    assert Image.open(io.BytesIO(saved[image])).size == SIZE


def test_the_canvas_window_keeps_every_one_pager_layer_field():
    plan = _plan(label="NOW AVAILABLE", brand_file_link="logo.png")
    fields = set()
    for layer in plan.layers:
        kept = content_router.ImageLayerSpec(**layer).model_dump(exclude_none=True)
        assert kept == {k: v for k, v in layer.items() if v is not None}
        fields |= set(layer)
    assert {"icon", "paths", "color_to", "point", "highlight", "outline"} <= fields
