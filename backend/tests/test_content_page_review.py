"""The review of a one-pager, line by line (28 Dec 2026, content_agent/page_review.py): a new page is judged against its
angle's note, only its weak lines are written again from the sources, the new lines are judged once more. Everything
else stays word for word. No network, no database, no model: the model is a fake that returns prepared answers."""
from __future__ import annotations

import copy

import pytest

from content_agent import llm_client as lc
from content_agent import page_angles as pa
from content_agent import page_review as pr
from content_agent import progress
from content_agent.page_review import Verdict
from content_agent.rules import ContentRules
from test_content_angles import ANGLES, PLAN, QUOTE, _plan  # noqa: F401
from test_content_one_pager import CAPTION, GOOD, GRAPHIC, SOURCES, TOPIC, _content, _pages

RESTORE = "can restore a site with one click"  # words of the topic's source
LINES = pr.page_lines(GRAPHIC, CAPTION)


def _verdicts(weak: dict | None = None, version: int = 1, lines=None) -> dict:
    """A review in which every line is fine except the ones in `weak` (line -> changed fields)."""
    return {"lines": [{"version": version, "line": n, "kind": "other", "fits": True, "plain": True, "why": "",
                       **(weak or {}).get(n, {})} for n in (lines or LINES)]}


def _line(line: str, text: str, quote: str = RESTORE, version: int = 1, icon: str = "") -> dict:
    support = [{"source": 1, "quote": quote}] if quote else []
    return {"version": version, "line": line, "text": text, "icon": icon,
            "citations": [{"text": text, "support": support}] if text else []}


ALL_FIT = {"subject": "how_to", "angles": []}


def _run(answers: list[dict], fit: dict = ALL_FIT, **kw):
    """The flow with the angle check answered first; returns the versions, the calls after that check, and the fake."""
    llm, fake = _content([fit, *answers])
    versions = llm.generate_versions(**{**TOPIC, **kw}, sources=SOURCES, source_fetcher=_pages, page_angles=ANGLES)
    calls = [c["tool_choice"]["name"] for c in fake.calls]
    assert calls[0] == "submit_fit"
    del fake.calls[0]
    return versions, calls[1:], fake


def _changed(change) -> dict:
    answer = copy.deepcopy(GOOD)
    change(answer["versions"][0])
    return answer


STEP = {"kind": "step", "fits": False, "why": "the reader has to do it"}
NEW = "Stolen passwords: One leaked login can expose a customer account."


# ---- the lines and the review ---------------------------------------------------------------------------------------
def test_a_page_as_named_lines():
    assert list(LINES) == ["title", "subtitle", "intro", *[f"1.{i}" for i in range(1, 6)],
                           *[f"2.{i}" for i in range(1, 6)], "footer", "caption"]
    page = pr.Page(1, "Problem to fix", "the note", GRAPHIC, CAPTION)
    text = pr.page_text(page)
    assert 'Section 1, headed "The Challenges It Solves":\n[1.1] Fake login pages:' in text
    asked = pr.review_input([page], {1: {"1.2"}})
    assert asked.endswith("Judge these lines of version 1: 1.2") and 'ANGLE "Problem to fix"\nthe note' in asked
    item = pr.review_schema([page], {1: {"1.2"}})["parameters"]["properties"]["lines"]["items"]
    assert item["properties"]["line"]["enum"] == ["1.2"]


def test_what_makes_a_line_weak():
    fine = Verdict("feature", True, True, "")
    assert pr.weakness("1.1", fine) == "" and pr.weakness("1.1", None) == ""
    # Whatever the review says of its place, a limit of the product or a cost is never a problem, feature or benefit.
    assert pr.weakness("1.1", Verdict("product_limit", True, True, "")).startswith("it is a limit")
    assert pr.weakness("2.1", Verdict("cost_or_caveat", True, True, "")) == "it is a cost or a caveat"
    assert pr.weakness("2.1", Verdict("cost_or_caveat", True, True, ""), tips=True) == ""  # a caveat among tips
    assert pr.weakness("1.1", Verdict("step", False, True, "")) == "it is a step, a setting or a tip"
    assert pr.weakness("title", Verdict("other", True, False, "names ETL")).startswith("too technical")
    tips = {"sections": [{"title": "Key Capabilities"}, {"title": "How to Get the Most Out of It"}]}
    assert pr.in_tips(tips, "2.1") and not pr.in_tips(tips, "1.1") and not pr.in_tips(tips, "title")


def test_answers_for_lines_that_do_not_exist_are_left_out():
    page = pr.Page(1, "", "", GRAPHIC, CAPTION)
    read = pr.read_review({"lines": [
        {"version": 1, "line": "1.9", "kind": "step", "fits": False, "plain": True, "why": ""},
        {"version": 2, "line": "1.1", "kind": "step", "fits": False, "plain": True, "why": ""},
        {"version": 1, "line": "1.1", "kind": "step", "fits": False, "plain": True, "why": "w"}]}, [page])
    assert read == {1: {"1.1": Verdict("step", False, True, "w")}}
    assert pr.read_review("nonsense", [page]) == {1: {}}
    weak = {1: {"1.1": "why"}}
    fixes = pr.read_fixes({"lines": [_line("1.1", "A: b."), _line("1.1", "C: d."), _line("1.2", "E: f."), 7]}, weak)
    assert list(fixes[1]) == ["1.1"] and fixes[1]["1.1"].text == "A: b."


def test_an_item_comes_back_as_a_title_and_a_line():
    weak = {1: {"1.1": "why", "1.2": "why", "footer": "why"}}
    answer = {"lines": [
        {**_line("1.1", "one leaked login can expose an account."), "title": "Stolen passwords"},
        {**_line("1.2", "Slow alerts: Teams hear too late."), "title": "Slow alerts"},
        {**_line("footer", "Want safer sites? Connect with us."), "title": "Footer"}]}
    texts = {n: f.text for n, f in pr.read_fixes(answer, weak)[1].items()}
    assert texts == {"1.1": "Stolen passwords: One leaked login can expose an account.",
                     "1.2": "Slow alerts: Teams hear too late.", "footer": "Want safer sites? Connect with us."}
    items = lc._tool_schema("one_pager", split_items=True)["parameters"]["properties"]["versions"]["items"]
    bullets = items["properties"]["graphic"]["properties"]["sections"]["items"]["properties"]["bullets"]["items"]
    assert list(bullets["properties"]) == ["title", "line"]
    for line in ("teams hear too late.", "Slow Alerts: Teams hear too late."):
        assert lc._item_text({"title": "Slow alerts", "line": line}) == "Slow alerts: Teams hear too late."


# ---- the flow -------------------------------------------------------------------------------------------------------
def test_a_page_with_no_weak_line_takes_one_small_call_more():
    [v], calls, fake = _run([PLAN, GOOD, _verdicts()])
    assert calls == ["submit_plan", "submit_versions", "submit_review"]
    assert pr.page_lines(v["graphic"], v["caption"]) == LINES
    review = fake.calls[2]["input"]
    assert ANGLES[0].text.strip() in review and "Admins review every detection" not in review  # no source text


def test_only_the_weak_line_changes():
    icons = ["shield", "clock", "bell", "refresh", "search"]
    icons = [i if i in lc.SECTION_ICONS else lc.SECTION_ICONS[n] for n, i in enumerate(icons)]
    first = _changed(lambda v: v["graphic"]["sections"][0].update(icons=list(icons)) or v.update(citations=[
        {"text": LINES["1.1"], "support": [{"source": 1, "quote": QUOTE}]},
        {"text": LINES["1.4"], "support": [{"source": 1, "quote": "Admins review every detection"}]}]))
    new_icon = next(i for i in lc.SECTION_ICONS if i not in icons)
    [v], calls, fake = _run([PLAN, first, _verdicts({"1.4": STEP}), {"lines": [
        _line("1.4", NEW, icon=new_icon), _line("1.1", "Not asked for: Leave this line alone.")]},
        _verdicts(lines=["1.4"])])
    assert calls[2:] == ["submit_review", "submit_lines", "submit_review"]
    assert pr.page_lines(v["graphic"], v["caption"]) == {**LINES, "1.4": NEW}
    assert v["graphic"]["sections"][0]["icons"] == [*icons[:3], new_icon, icons[4]]
    cited = {c["text"]: c["support"] for c in v["citations"] if c["support"]}
    assert set(cited) == {LINES["1.1"], NEW}  # the untouched line keeps its source, the new one brings its own
    fix = fake.calls[3]
    assert "- [1.4] it is a step, a setting or a tip: the reader has to do it" in fix["input"]
    assert "Admins review every detection" in fix["input"]  # the fix gets the sources
    assert fix["tools"][0]["parameters"]["properties"]["lines"]["items"]["properties"]["line"]["enum"] == ["1.4"]
    assert fake.calls[4]["input"].endswith("Judge these lines of version 1: 1.4")  # only the new line again


@pytest.mark.parametrize("fix", [
    _line("1.4", NEW, quote="sites are always restored within five minutes"),  # words in no source
    _line("1.4", NEW, quote=""),  # names no source
    _line("1.4", "No title or colon in this line at all."),
    _line("1.4", "Stolen passwords: One leaked login can expose a customer"),  # cut off
    _line("1.4", "Faster ETL recovery: Restore the metadata schema with one click."),  # breaks a rule the old didn't
    _line("1.4", LINES["1.1"]),  # another line's point
    _line("1.4", ""),  # the sources give no better one
])
def test_a_new_line_that_does_not_hold_is_refused(fix):
    [v], calls, _ = _run([PLAN, GOOD, _verdicts({"1.4": STEP}), {"lines": [fix]}])
    assert calls[-1] == "submit_lines"  # nothing changed, nothing to judge again
    assert pr.page_lines(v["graphic"], v["caption"]) == LINES
    # The section has only the 5 items asked for, so the weak line stays and is shown.
    assert any(w.startswith("section 1 item 4 (\"Sites flagged by mistake\"): it is a step") for w in
               v["validation_warnings"])


def _with_spares() -> tuple[dict, list[str]]:
    """An answer with two items more in Section 2 and icons in Section 1; its lines' names."""
    def change(v):
        v["graphic"]["sections"][1]["bullets"][1:1] = ["Clear names: Rename the fields before you begin."]
        v["graphic"]["sections"][1]["bullets"].append("Happier visitors: Customers trust the pages they sign in to.")
    answer = _changed(change)
    return answer, list(pr.page_lines(answer["versions"][0]["graphic"], CAPTION))


def test_a_weak_item_is_left_out_not_reworded_when_there_are_spare_ones():
    first, lines = _with_spares()
    [v], calls, fake = _run([PLAN, first, _verdicts({"2.2": STEP}, lines=lines)])
    assert calls == ["submit_plan", "submit_versions", "submit_review"]  # no slow rewrite, no re-check
    assert v["graphic"]["sections"][1]["bullets"] == [*GRAPHIC["sections"][1]["bullets"],
                                                      "Happier visitors: Customers trust the pages they sign in to."]
    assert v["validation_warnings"] == []
    writer = fake.calls[1]["instructions"]
    assert "7 or 8 items in `bullets`" in writer and "keeps only the best 5 to 6 items" in writer


def test_spare_items_are_left_out_from_the_end_when_all_are_good():
    first, lines = _with_spares()
    [v], _, _ = _run([PLAN, first, _verdicts(lines=lines)])
    assert v["graphic"]["sections"][1]["bullets"] == first["versions"][0]["graphic"]["sections"][1]["bullets"][:6]


def test_the_pick_keeps_icons_with_their_items_and_drops_what_the_review_named_first():
    g = {"sections": [{"title": "S", "bullets": list("abcdefg"), "icons": list("1234567")}]}
    # Three weak ones, room to drop two: the two the review itself found go, the one a code check named stays.
    page, names = pr.pick(g, {"1.2": "x", "1.4": "x", "1.7": "x"}, {"1.2", "1.4"}, (5, 6))
    assert page["sections"][0]["bullets"] == list("acefg") and page["sections"][0]["icons"] == list("13567")
    assert names == {"1.1": "1.1", "1.2": "1.3", "1.3": "1.5", "1.4": "1.6", "1.5": "1.7"}
    assert g["sections"][0]["bullets"] == list("abcdefg")  # the answer itself is not touched


def test_a_new_line_still_weak_stays_and_is_shown_when_the_section_is_at_its_minimum():
    [v], _, _ = _run([PLAN, GOOD, _verdicts({"1.4": STEP}), {"lines": [_line("1.4", NEW)]},
                      _verdicts({"1.4": {"plain": False, "why": "unclear"}}, lines=["1.4"])])
    assert v["graphic"]["sections"][0]["bullets"][3] == NEW
    assert 'section 1 item 4 ("Stolen passwords"): too technical for a business reader: unclear' in (
        v["validation_warnings"])


def test_a_line_a_code_check_names_is_fixed_too_in_place_of_a_second_full_answer():
    bad = _changed(lambda v: v["graphic"].update(cta_line="Let's talk."))
    [v], calls, fake = _run([PLAN, bad, _verdicts(), {"lines": [
        _line("footer", "Want safer Power Pages sites? Connect with us.", quote="")]}, _verdicts(lines=["footer"])])
    assert calls.count("submit_versions") == 1 and "- [footer] " in fake.calls[3]["input"]
    assert v["graphic"]["cta_line"] == "Want safer Power Pages sites? Connect with us."
    assert v["validation_warnings"] == []


def test_a_weak_caption_is_written_again_whole():
    bad = _changed(lambda v: v.update(caption=CAPTION.replace("scans public sites around the clock",
                                                              "scans the ETL metadata schema around the clock")))
    [v], calls, _ = _run([PLAN, bad, _verdicts(), {"lines": [{
        "version": 1, "line": "caption", "text": CAPTION, "icon": "", "citations": []}]}, _verdicts(lines=["caption"])])
    assert v["caption"] == CAPTION and v["graphic"]["sections"] and calls.count("submit_versions") == 1


def test_every_version_is_fixed_on_its_own_lines():
    two = copy.deepcopy(GOOD)
    other = copy.deepcopy(two["versions"][0])
    two["versions"].append(other)
    review = {"lines": _verdicts({"1.4": STEP})["lines"] + _verdicts({"2.4": STEP}, version=2)["lines"]}
    llm, fake = _content([review, {"lines": [_line("1.4", NEW), _line("2.4", "One place: Every detection is in one "
                                                                      "admin center.", "Admins review every detection",
                                                                      version=2)]},
                          {"lines": _verdicts(lines=["1.4"])["lines"] + _verdicts(version=2, lines=["2.4"])["lines"]}])
    from content_agent import citations as cites

    sources = [cites.Source(number=1, source="s", title="t", url="u", published=None, is_primary=True, read=True,
                            text=_pages(SOURCES[0]["url"]).text)]
    plan = pa.PagePlan([_plan(PLAN).versions[0]] * 2)
    out = llm.review_and_fix(
        [{"slot": i, "graphic": v["graphic"], "caption": v["caption"], "citations": []}
         for i, v in enumerate(two["versions"])],
        problems_of=lambda g, c, i: [], page_angles=ANGLES, plan=plan, sources=sources, rules=ContentRules())
    assert pr.page_lines(out[0]["graphic"], out[0]["caption"]) == {**LINES, "1.4": NEW}
    changed = pr.page_lines(out[1]["graphic"], out[1]["caption"])
    assert {n for n, t in changed.items() if t != LINES[n]} == {"2.4"}
    assert len(fake.calls) == 3  # one review, one fix, one re-check for both


def _steps(answers: list[dict], **kw) -> list[str]:
    seen: list[list[str]] = []
    with progress.listen(lambda name, text: seen.append([text]), lambda note: seen[-1].append(note)):
        _run(answers, **kw)
    return [" | ".join(s) for s in seen]


def test_every_step_is_told_with_what_came_out_of_it():
    first, lines = _with_spares()
    first["versions"][0]["graphic"]["cta_line"] = "Let's talk."
    steps = _steps([PLAN, first, _verdicts({"2.2": STEP}, lines=lines),
                    {"lines": [_line("footer", "Want safer Power Pages sites? Connect with us.", quote="")]},
                    _verdicts(lines=["footer"])], fit={"subject": "one_feature", "angles": [
                        {"angle": "By team", "rules_out": "no teams", "true_here": False}]})
    assert steps == [
        "Reading 1 source | Read 1 of 1 in full",
        "Checking which page angles suit the topic | 2 of 3 suit it; not By team",
        "Picking the page angle and pulling the facts from the sources | “Problem to fix”, with 2 facts",
        "Writing the text on the image and the caption | 12 points to choose from",
        *[s for s in steps if s.startswith("Checking it against the content rules | ")],
        "Reviewing every line against the page angle | Kept the best points, left out 1; 1 line to rewrite",
        "Rewriting 1 weak line from the sources | Rewrote the footer",
        "Checking the 1 new line once more | All fine",
    ]
    assert len(steps) == 8


def test_steps_say_when_something_did_not_work_and_never_stop_the_post():
    steps = _steps([PLAN, GOOD, {"lines": []}])
    assert steps[-1] == "Reviewing every line against the page angle | Didn't work; going on without it"

    def broken(*_):
        raise RuntimeError("the page is gone")

    with progress.listen(broken, broken):
        [v], _, _ = _run([PLAN, GOOD, _verdicts()])
    assert v["caption"] == CAPTION


# ---- when it can't run ----------------------------------------------------------------------------------------------
def test_a_failed_review_falls_back_to_the_full_second_answer():
    bad = _changed(lambda v: v["graphic"].update(cta_line="Let's talk."))
    [v], calls, _ = _run([PLAN, bad, {"lines": []}, GOOD])
    assert calls == ["submit_plan", "submit_versions", "submit_review", "submit_versions"]
    assert v["graphic"]["cta_line"] == GRAPHIC["cta_line"]
    [v], calls, _ = _run([PLAN, GOOD, {"lines": []}])  # nothing wrong in code: the page stays as it is
    assert len(calls) == 3 and pr.page_lines(v["graphic"], v["caption"]) == LINES
    first, _ = _with_spares()
    [v], _, _ = _run([PLAN, first, {"lines": []}, first])  # without a review the checks choose, never 7 items
    assert len(v["graphic"]["sections"][1]["bullets"]) in (5, 6)


def test_a_failed_recheck_keeps_the_new_lines():
    [v], _, _ = _run([PLAN, GOOD, _verdicts({"1.4": STEP}), {"lines": [_line("1.4", NEW)]}, {"lines": []}])
    assert v["graphic"]["sections"][0]["bullets"][3] == NEW


def test_a_page_at_fault_as_a_whole_is_written_again_first_then_reviewed():
    short = _changed(lambda v: v["graphic"]["sections"][1].update(bullets=GRAPHIC["sections"][1]["bullets"][:2]))
    _, calls, _ = _run([PLAN, short, GOOD, _verdicts()])
    assert calls == ["submit_plan", "submit_versions", "submit_versions", "submit_review"]


def test_the_switch_brings_back_the_flow_without_a_review(monkeypatch):
    monkeypatch.setenv("CONTENT_PAGE_REVIEW", "0")
    bad = _changed(lambda v: v["graphic"].update(cta_line="Let's talk."))
    llm, fake = _content([PLAN, bad, GOOD])
    llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages, page_angles=ANGLES)
    assert [c["tool_choice"]["name"] for c in fake.calls] == ["submit_plan", "submit_versions", "submit_versions"]
    assert "SPARE ITEMS" not in fake.calls[1]["instructions"]


# ---- only angles whose "Use when" is true are offered to the brief -----------------------------------------------------
def _fit(out: list[str]) -> dict:
    return {"subject": "one_feature", "angles": [
        {"angle": a.title, "rules_out": "x" if a.title in out else "", "true_here": a.title not in out}
        for a in ANGLES]}


def test_an_angle_that_is_ruled_out_is_never_offered():
    [v], _, fake = _run([PLAN, GOOD, _verdicts()], fit=_fit(["Problem to fix", "By team"]))
    assert v["angle"] == "Feature explainer"  # the brief's answer named an angle it was not offered
    offered = fake.calls[0]["tools"][0]["parameters"]["properties"]["versions"]["items"]["properties"]["angle"]["enum"]
    assert offered == ["Feature explainer"] and '- "By team"' not in fake.calls[0]["instructions"]
    assert [a.title for a in pa.read_fit(_fit([a.title for a in ANGLES]), ANGLES)] == [a.title for a in ANGLES]
    assert pa.read_fit("nonsense", ANGLES) == ANGLES


def test_an_angle_the_person_asked_for_is_not_checked():
    llm, fake = _content([PLAN, GOOD, _verdicts()])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages, page_angles=ANGLES,
                                asked_angle="Problem to fix")
    assert fake.calls[0]["tool_choice"]["name"] == "submit_plan" and v["angle"] == "Problem to fix"
