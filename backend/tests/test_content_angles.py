"""Page angles (24 Dec 2026): Marketing's ways of building a one-pager's page live in the notebook as content-angle
notes. A source brief picks each version's angle from the topic's sources and pulls the points it needs (only those
whose words really are in a source), then the writer builds the page in that angle. Without angles, or when the brief
fails, the page is written exactly as before. Each version keeps its angle; edits carry it over."""
from __future__ import annotations

import copy

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.notebook import notebook_block
from agent.tools.registry import ToolContext, execute_tool
from app import activity
from app import content_rules as store_rules
from app.auth import CurrentUser, get_current_user
from app.db.models import AgentNote, AuditLog, Post, PostVersion
from app.routers import assistant, content
from content_agent import llm_client as lc
from content_agent import page_angles as pa
from content_agent.page_angles import PageAngle
from agent_fakes import ADA, JOY, MIA, agent_db  # noqa: F401
from test_agent_posts import act, add_post, add_topic, pipeline, preview, written  # noqa: F401
from test_content_one_pager import GOOD, GRAPHIC, SOURCES, TOPIC, _FakeResponses, _content, _pages

PROBLEM = PageAngle(1, "Problem to fix", """Use when: the sources name problems the product removes.
Pull from the sources: each problem and how the product solves it.
Title style: the product and what it stops.
Section 1: The Challenges It Solves - one problem per item.
Section 2: How the product Helps - one outcome per item.
Example (text on the image only):
Phishing Detection for Power Pages
Fake login pages: Phishing pages can hide on public portals.""")
FEATURE = PageAngle(2, "Feature explainer", """Use when: the source is about one new feature.
Pull from the sources: what it does and what each part brings.
Section 1: Key Capabilities.
Section 2: Key Benefits.
Example:
CodeQL for Power Pages
Code scanning: Finds risky code before it ships.""")
TEAMS = PageAngle(3, "By team", "Use when: the sources say how several teams use it.\nSection 1: one item per team.")
ANGLES = [PROBLEM, FEATURE, TEAMS]

QUOTE = "continuously scans public Power Pages sites"  # words from the topic's source (test_content_one_pager.PAGE)
PLAN = {"versions": [{
    "angle": "Problem to fix",
    "why": "The source names the phishing problem the agent removes.",
    "points": [
        {"point": "The agent scans public sites all the time.", "source": 1, "quote": QUOTE},
        {"point": "Admins restore a flagged site quickly.", "source": 1, "quote": "restore a site with one click"},
        {"point": "It blocks every attack.", "source": 1, "quote": "blocks every attack in real time"},  # not in it
    ],
    "missing": ["How long a scan takes"],
}]}


def _plan(payload: dict, **kw) -> pa.PagePlan | None:
    from content_agent import citations as cites

    sources = [cites.Source(number=1, source="Power Pages blog", title="Phishing detection agent for Power Pages",
                            url=SOURCES[0]["url"], published=None, is_primary=True, read=True,
                            text=("The agent continuously scans public Power Pages sites and identifies suspicious "
                                  "behavior. Admins review every detection in the Power Platform admin center and can "
                                  "restore a site with one click."))]
    kw.setdefault("version_count", 1)
    return pa.read_plan(payload, angles=ANGLES, sources=sources, **kw)


@pytest.fixture(autouse=True)
def _writer_alone(monkeypatch):
    """These tests are about the brief and the writer; the review after them has its own (test_content_page_review)."""
    monkeypatch.setenv("CONTENT_PAGE_REVIEW", "0")


# ---- step 1: the source brief ----------------------------------------------------------------------------------------
def test_the_brief_reads_every_angle_without_its_example():
    instructions = pa.plan_instructions(
        topic_name="Phishing detection", caption="c", short_brief="b", sources=[], angles=ANGLES, version_count=2,
        items="5 or 6", recent=["Feature explainer"], taken=["By team"], asked=None,
    )
    assert '- "Problem to fix"' in instructions and "Use when: the sources name problems" in instructions
    assert "Use when: the sources say how several teams use it." in instructions
    assert "Phishing Detection for Power Pages" not in instructions and "CodeQL" not in instructions  # no examples
    assert "Give the versions different angles" in instructions
    assert 'The latest posts used these angles, newest first: "Feature explainer"' in instructions
    assert 'This post already has versions with these angles: "By team"' in instructions
    assert "The person asked for the angle" not in instructions
    asked = pa.plan_instructions(topic_name="t", caption="", short_brief="", sources=[], angles=ANGLES,
                                 version_count=1, items="5 or 6", asked="By team")
    assert 'The person asked for the angle "By team"' in asked and "different angles" not in asked
    schema = pa.plan_schema(ANGLES)
    assert schema["name"] == "submit_plan" and schema["strict"] is True
    version = schema["parameters"]["properties"]["versions"]["items"]
    assert version["properties"]["angle"]["enum"] == ["Problem to fix", "Feature explainer", "By team"]


def test_points_whose_words_are_in_no_source_are_dropped():
    plan = _plan(PLAN)
    [v] = plan.versions
    assert v.angle == "Problem to fix" and v.why.startswith("The source names")
    assert [p.text for p in v.points] == ["The agent scans public sites all the time.",
                                          "Admins restore a flagged site quickly."]
    assert all(p.source == 1 for p in v.points) and plan.dropped == 1
    assert v.missing == ["How long a scan takes"]


def test_a_point_under_the_wrong_source_number_is_kept_with_the_right_one():
    payload = copy.deepcopy(PLAN)
    payload["versions"][0]["points"] = [{"point": "It scans all the time.", "source": 4, "quote": QUOTE}]
    assert [(p.text, p.source) for p in _plan(payload).versions[0].points] == [("It scans all the time.", 1)]


def test_an_angle_the_notebook_has_not_becomes_one_not_used_lately():
    payload = copy.deepcopy(PLAN)
    payload["versions"][0]["angle"] = "Mystery angle"
    assert _plan(payload).versions[0].angle == "Problem to fix"  # the first live one
    avoided = _plan(payload, recent=["Problem to fix"]).versions[0].angle
    assert avoided == "Feature explainer"
    assert _plan(payload, recent=["Problem to fix"], taken=["Feature explainer"]).versions[0].angle == "By team"
    payload["versions"][0]["angle"] = "problem TO fix!"  # case and punctuation aside, it is the same angle
    assert _plan(payload).versions[0].angle == "Problem to fix"
    assert pa.match_angle("What’s new", [PageAngle(9, "What's new", "x")]).id == 9


def test_fewer_answers_are_used_in_turn_and_an_asked_angle_wins():
    payload = {"versions": [dict(PLAN["versions"][0]), dict(PLAN["versions"][0], angle="Feature explainer")]}
    assert [v.angle for v in _plan(payload, version_count=3).versions] == [
        "Problem to fix", "Feature explainer", "Problem to fix"]
    assert {v.angle for v in _plan(payload, version_count=3, asked="by team").versions} == {"By team"}
    assert _plan({"versions": []}) is None and _plan({"nothing": 1}) is None and _plan([1, 2]) is None


def test_an_angles_guide_and_example_and_its_short_form():
    assert PROBLEM.guide.endswith("one outcome per item.") and PROBLEM.example.startswith("Example (text on the image")
    assert TEAMS.example == "" and TEAMS.guide == TEAMS.text
    unlabelled = PageAngle(4, "Plain", "Example pages are not needed here.\nJust write it short.")
    assert unlabelled.guide == unlabelled.text.strip() and unlabelled.example == ""  # an Example label must follow text
    assert pa.use_when(PROBLEM.text) == "the sources name problems the product removes."
    assert pa.use_when("No label here\nSecond line") == "No label here"
    assert pa.use_when("Use when: " + "x " * 200, limit=20).endswith("…")


# ---- step 2: the writer --------------------------------------------------------------------------------------------
def test_each_version_is_written_in_its_angle_from_its_checked_points():
    llm, fake = _content([PLAN, GOOD])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages, page_angles=ANGLES,
                                recent_angles=["Feature explainer"])
    assert [c["tool_choice"]["name"] for c in fake.calls] == ["submit_plan", "submit_versions"]
    brief = fake.calls[0]["instructions"]
    assert "PAGE ANGLES (Marketing's ways" in brief and "Phishing Detection for Power Pages" not in brief
    assert "[1]" in brief or "Source 1" in brief or "SOURCE 1" in brief  # the numbered sources

    writer = fake.calls[1]["instructions"]
    assert "PAGE ANGLE (how Marketing builds this page" in writer
    assert PROBLEM.text.strip() in writer  # the chosen angle's whole note, its example included
    assert FEATURE.text.strip() not in writer  # an angle no version uses is left out
    assert f'- The agent scans public sites all the time. [source 1: "{QUOTE}"]' in writer
    assert "It blocks every attack." not in writer  # dropped: its words are in no source
    assert "Not in the sources (don't fill these in): How long a scan takes" in writer
    assert "Test: the item is still true if the product did not exist." not in writer  # no fixed section text
    fixed_example = lc._EXAMPLES["one_pager"][: lc._EXAMPLES["one_pager"].index("Captions in our house style")]
    assert fixed_example.strip()[:200] not in writer  # nor the fixed example page
    assert lc._ONE_PAGER_CAPTION_EXAMPLES.strip()[:200] in writer  # caption examples are kept
    assert v["angle"] == "Problem to fix" and v["angle_reason"].startswith("The source names")


class _FailingFirst(_FakeResponses):
    """The model's first call (the brief) fails; the writer's answers as usual."""

    def create(self, **kwargs):
        if not self.calls:
            self.calls.append(kwargs)
            raise RuntimeError("the model timed out")
        return super().create(**kwargs)


def _writer_prompt(fake) -> tuple[str, str]:
    call = next(c for c in fake.calls if c["tool_choice"]["name"] == "submit_versions")
    return call["instructions"], call["input"]


def test_without_angles_or_when_the_brief_fails_the_page_is_written_as_before():
    llm, fake = _content([GOOD])
    [before] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 1 and before["angle"] is None and before["angle_reason"] is None
    baseline = _writer_prompt(fake)
    assert "Test: the item is still true if the product did not exist." in baseline[0]
    assert "PAGE ANGLE" not in baseline[0]

    llm, fake = _content([GOOD])
    fake.__class__ = _FailingFirst
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages, page_angles=ANGLES)
    assert len(fake.calls) == 2 and _writer_prompt(fake) == baseline and v["angle"] is None

    llm, fake = _content([{"versions": []}, GOOD])  # a brief that names no version
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages, page_angles=ANGLES)
    assert _writer_prompt(fake) == baseline and v["angle"] is None


def test_a_fresh_version_picks_an_angle_the_post_does_not_have_yet():
    llm, fake = _content([dict(PLAN, versions=[dict(PLAN["versions"][0], angle="Mystery")]), GOOD])
    existing = [{"headline": "Old headline", "hook": "Old hook.", "angle": "Problem to fix"}]
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages, page_angles=ANGLES,
                                existing_versions=existing)
    assert 'This post already has versions with these angles: "Problem to fix"' in fake.calls[0]["instructions"]
    assert v["angle"] == "Feature explainer"  # the brief's answer was unknown: the first angle the post hasn't


def test_the_writer_block_says_when_no_point_came_back_checked():
    plan = pa.PagePlan(versions=[pa.VersionPlan(angle="By team", why="")])
    block = pa.writer_block(plan, ANGLES)
    assert 'Version 1: the angle "By team".' in block
    assert "Points to use: none came back checked; take them from the numbered sources." in block
    assert block.count('Angle "By team":') == 1


# ---- the checks follow the headings the angle gives ----------------------------------------------------------------
def test_steps_are_fine_in_section_2_unless_it_is_headed_as_benefits():
    g = copy.deepcopy(GRAPHIC)
    g["sections"][1]["bullets"][0] = "Fix before instructing: Resolve modeling issues first, then add AI instructions."
    g["sections"][1]["bullets"][1] = "Git-based reviews: Keep the agent definition in Git alongside the app."
    assert len(lc.placement_problems(g["sections"])) == 2  # under "How Power Pages Helps"
    for heading in ("How to Get Started", "Where It Fits", "For Each Team"):
        g["sections"][1]["title"] = heading
        assert lc.placement_problems(g["sections"]) == [], heading
    for heading in ("Key Benefits", "Why It Matters", "What It Means for Your Business", "What the Shift Brings",
                    "What Makes It Valuable for You?"):
        g["sections"][1]["title"] = heading
        assert len(lc.placement_problems(g["sections"])) == 2, heading


# ---- the angles in the notebook --------------------------------------------------------------------------------------
@pytest.fixture
def api(agent_db):
    app = FastAPI()
    app.include_router(assistant.router)
    who = {"person": JOY}

    def current_user():
        p = who["person"]
        return CurrentUser(id=p.id, email=f"{p.name.lower()}@example.test", name=p.name, role=p.role)

    app.dependency_overrides[get_current_user] = current_user
    client = TestClient(app)
    client.as_ = lambda person: (who.update(person=person), client)[1]
    return client


def _angle(api, title: str, content: str = "Use when: the sources name problems.\nSection 1: Challenges."):
    return api.post("/assistant/notes", json={"kind": "content_angle", "title": title, "content": content})


def test_anyone_can_add_change_and_archive_an_angle_and_it_is_in_the_activity_log(api, agent_db):
    made = _angle(api, "Problem to fix")  # Joy is a User
    assert made.status_code == 201
    note = made.json()
    assert api.patch(f"/assistant/notes/{note['id']}", json={"content": "Use when: a release."}).status_code == 200
    assert api.patch(f"/assistant/notes/{note['id']}", json={"kind": "rule"}).status_code == 403  # stays an angle
    with agent_db() as s:
        row = s.query(AuditLog).filter_by(action="assistant_note_added").one()
        assert activity._extra(row.action, row.details) == ["Content angle"]
        assert [a.title for a in store_rules.page_angles(s)] == ["Problem to fix"]
    assert api.patch(f"/assistant/notes/{note['id']}", json={"status": "archived"}).status_code == 200
    with agent_db() as s:
        assert store_rules.page_angles(s) == []


def test_an_angle_title_is_short_and_its_own(api, agent_db):
    long = _angle(api, "x" * 31)
    assert long.status_code == 400 and "at most 30 characters" in long.json()["detail"]
    first = _angle(api, "By team").json()
    taken = _angle(api, "by Team")
    assert taken.status_code == 400 and "already has this title" in taken.json()["detail"]
    other = _angle(api, "Where it fits").json()
    renamed = api.patch(f"/assistant/notes/{other['id']}", json={"title": "By team"})
    assert renamed.status_code == 400 and "already has this title" in renamed.json()["detail"]
    api.patch(f"/assistant/notes/{first['id']}", json={"status": "archived"})
    assert _angle(api, "By team").status_code == 201  # an archived angle's title is free again


def test_the_notebook_holds_twelve_live_angles_at_most(api, agent_db):
    with agent_db() as s:
        s.add_all([AgentNote(kind="content_angle", title=f"Angle {i}", content="x", status="active")
                   for i in range(12)])
        s.add(AgentNote(kind="content_angle", title="Old angle", content="x", status="archived"))
    r = _angle(api, "One more")
    assert r.status_code == 400 and "12 content angles at most" in r.json()["detail"]
    with agent_db() as s:
        old = s.query(AgentNote).filter_by(title="Old angle").one().id
    back = api.as_(JOY).patch(f"/assistant/notes/{old}", json={"status": "active"})
    assert back.status_code == 400 and "12 content angles at most" in back.json()["detail"]


def test_the_assistant_sees_an_angle_in_short_and_reads_it_whole(agent_db):
    with agent_db() as s:
        s.add(AgentNote(kind="content_angle", title=PROBLEM.title, content=PROBLEM.text, status="active"))
        s.flush()
        note = s.query(AgentNote).one()
        block = notebook_block([note])
        note_id = note.id
    assert (f"content_angle - Problem to fix: Use when: the sources name problems the product removes. "
            f"(the whole note: read_note {note_id})") in block
    assert "Phishing Detection for Power Pages" not in block
    ctx = ToolContext(conversation_id=1, user_id=JOY.id, user_name=JOY.name, user_role=JOY.role)
    out = execute_tool(ctx, {"id": "t1", "name": "read_note", "input": {"note_id": note_id}})
    text = out.content[0]["text"]
    assert not out.is_error and text.startswith(f"Note {note_id} (Content angle): Problem to fix\n\n")
    assert PROBLEM.text in text
    missing = execute_tool(ctx, {"id": "t2", "name": "read_note", "input": {"note_id": 999}})
    assert missing.is_error and "There is no note 999." in missing.content[0]["text"]


# ---- making posts: the angle is saved, shown and carried over -------------------------------------------------------
def _live_angles(get_session):
    with get_session() as s:
        for a in ANGLES:
            s.add(AgentNote(kind="content_angle", title=a.title, content=a.text, status="active"))


def test_the_content_agent_gets_the_live_angles_the_recent_ones_and_the_asked_one(agent_db, monkeypatch):
    seen = {}

    class FakeContent:
        def __init__(self, config):
            pass

        def generate_versions(self, **kw):
            seen.update(kw)
            return []

    monkeypatch.setattr(content, "ContentLLM", FakeContent)
    _live_angles(agent_db)
    topic = add_topic(agent_db)
    older = add_post(agent_db, topic, versions=2)
    newer = add_post(agent_db, topic, versions=1)
    with agent_db() as s:
        for post, number, angle in ((older, 1, "By team"), (older, 2, "Feature explainer"), (newer, 1, "Problem to fix")):
            s.query(PostVersion).filter_by(post_id=post, version_number=number).update({PostVersion.angle: angle})
    content._run_content_llm(topic, "LinkedIn", 1, content.load_config(), angle="by team")
    assert [a.title for a in seen["page_angles"]] == ["Problem to fix", "Feature explainer", "By team"]
    assert seen["recent_angles"] == ["Problem to fix", "Feature explainer"]  # newest post first, its newest version
    assert seen["asked_angle"] == "By team"
    with pytest.raises(content._ContentGenerationError, match="no content angle called"):
        content._run_content_llm(topic, "LinkedIn", 1, content.load_config(), angle="Nope")


def test_without_live_angles_the_content_agent_gets_none(agent_db, monkeypatch):
    seen = {}

    class FakeContent:
        def __init__(self, config):
            pass

        def generate_versions(self, **kw):
            seen.update(kw)
            return []

    monkeypatch.setattr(content, "ContentLLM", FakeContent)
    content._run_content_llm(add_topic(agent_db), "LinkedIn", 1, content.load_config())
    assert list(seen["page_angles"]) == [] and seen["asked_angle"] is None


def test_a_post_made_in_an_angle_keeps_it_and_says_why(agent_db, pipeline, monkeypatch):
    _live_angles(agent_db)
    topic = add_topic(agent_db)

    def write(topic_id, platform_name, version_count, config, layout="auto", existing_versions=None, post_id=None,
              reference_files=None, angle=None):
        pipeline["write"].append({"angle": angle, "existing": existing_versions})
        return [written(i + 1, angle=angle or "Problem to fix", angle_reason="The source names teams.")
                for i in range(version_count)], 1, 1

    monkeypatch.setattr(content, "_run_content_llm", write)
    card = preview("generate_post", {"topic_id": topic, "angle": "by TEAM"})
    assert any("in the content angle “By team”" in line for line in card.lines)
    out, text, _ = act("generate_post", {"topic_id": topic, "version_count": 1, "angle": "by TEAM"})
    assert not out.is_error and pipeline["write"][0]["angle"] == "By team"
    assert "Page angle: By team (why: The source names teams.)" in text
    with agent_db() as s:
        post = s.query(Post).one().id
        assert s.query(PostVersion).filter_by(post_id=post).one().angle == "By team"
        row = s.query(AuditLog).filter_by(action="content_generate").one()
        assert row.details["angles"] == [{"angle": "By team", "why": "The source names teams."}]

    out, text, _ = act("regenerate_version", {"post_id": post, "version_number": 1, "angle": "Feature explainer"})
    assert not out.is_error and "in the page angle “Feature explainer”" in text
    assert pipeline["write"][1]["angle"] == "Feature explainer"
    assert pipeline["write"][1]["existing"][0]["angle"] == "By team"  # the brief sees the post's angles
    with agent_db() as s:
        assert s.query(PostVersion).filter_by(post_id=post, version_number=2).one().angle == "Feature explainer"

    out, text, _ = act("edit_post", {"post_id": post, "version_number": 1, "change_request": "Shorter",
                                     "save_as": "new"})
    assert not out.is_error
    with agent_db() as s:
        assert s.query(PostVersion).filter_by(post_id=post, version_number=3).one().angle == "By team"  # carried over

    out, text, _ = act("read_post", {"post_id": post})
    assert "Page angle: By team" in text


def test_an_angle_the_notebook_has_not_is_refused_naming_the_live_ones(agent_db, pipeline):
    _live_angles(agent_db)
    topic = add_topic(agent_db)
    out = preview("generate_post", {"topic_id": topic, "angle": "Bottom line first"})
    text = out.content[0]["text"]
    assert out.is_error and "There is no content angle called “Bottom line first”" in text
    assert "“Problem to fix”, “Feature explainer”, “By team”" in text
    out, text, _ = act("generate_post", {"topic_id": topic, "angle": "Bottom line first"})
    assert out.is_error and pipeline["write"] == []


# ---- Section 2 never says Section 1 again (the user, 24 Dec 2026, after post 74) ------------------------------------
FABRIC = [
    {"title": "What's New with Microsoft Fabric", "body": "", "bullets": [
        "Data engineering agent: Agentic assistance for building and managing data systems.",
        "Osmos acquisition: Accelerates autonomous data engineering in Fabric.",
        "Fabric Policies (Preview): More granular, auditable governance than tenant-wide controls.",
        "OneLake Catalog (Generally Available): Centralized place to understand and govern the Fabric data estate.",
        "Eventstreams and AI Skills: Turn mixed events into real-time action with agent-built pipelines.",
        "Dataflow Gen2: Faster data transformation at lower cost, per published benchmarks."]},
    {"title": "Why It Matters", "body": "", "bullets": [
        "Faster data engineering: Agents reduce time to build and operate data systems.",
        "Stronger governance: Fabric Policies and OneLake centralize controls with auditable rules.",
        "Lower transformation costs: Dataflow Gen2 reduces transform time and cost.",
        "Improved risk response: Govern Skills help identify risks, reason over environments, and act at scale.",
        "Real-time actions: Eventstreams shapes, enriches and promotes live data into business action.",
        "Easier modernization: Guided paths simplify migrating from Azure Data Factory and Synapse to Fabric."]},
]


def test_a_section_2_item_that_says_a_section_1_item_again_is_sent_back():
    problems = lc.restated_items(FABRIC, "AI-Era Highlights in Microsoft Fabric")
    assert [p.split(" again")[0] for p in problems] == [
        'section 2 item 2 says section 1 item 3 ("Fabric Policies")',
        'section 2 item 3 says section 1 item 6 ("Dataflow Gen2")',
        'section 2 item 5 says section 1 item 5 ("Eventstreams")',  # one part of "Eventstreams and AI Skills"
    ]
    assert "a different kind of point, as the page's angle says" in problems[0]
    g = dict(GRAPHIC, headline="AI-Era Highlights in Microsoft Fabric", sections=FABRIC)
    assert sum("says section 1 item" in p for p in lc.check_graphic(g, "one_pager", [])) == 3


def test_naming_a_feature_to_say_something_new_about_it_is_fine():
    fits = [
        {"title": "Key Capabilities", "bullets": [
            "Copilot agents: Automate routine follow-ups across teams.",
            "Live dashboards: See stock and orders in one view."]},
        {"title": "Where It Fits", "bullets": [
            "Manufacturing: Copilot agents flag supply delays before lines stop.",  # the feature, a new point
            "Retail: Live dashboards help stores plan staff for busy weekends."]},
    ]
    assert lc.restated_items(fits) == []
    by_team = [
        {"title": "Copilot for Your Teams", "bullets": ["Merchandiser: Get promotions live before an opportunity passes."]},
        {"title": "What Your Teams Gain", "bullets": [
            "Faster promotions: Merchandisers can publish offers before opportunities pass."]},  # the same point
    ]
    assert len(lc.restated_items(by_team)) == 1


def test_under_a_challenges_heading_section_2_may_answer_section_1_in_its_words():
    answers = [
        {"title": "The Challenges It Solves", "bullets": ["Phishing pages: Fake sign-in pages hide on public portals."]},
        {"title": "How the Agent Helps", "bullets": ["Phishing pages removed: Fake sign-in pages on public portals are "
                                                     "taken down."]},
    ]
    assert lc.restated_items(answers) == []
    assert lc.restated_items(GRAPHIC["sections"], GRAPHIC["headline"]) == []
    assert lc.restated_items([FABRIC[0]]) == [] and lc.restated_items([]) == []


def test_a_page_with_a_repeat_is_written_once_more():
    repeat = copy.deepcopy(GOOD)
    repeat["versions"][0]["graphic"]["sections"] = [
        {"title": "Key Capabilities", "body": "", "bullets": [
            "Continuous scanning: The agent scans public sites around the clock for phishing.",
            "Clear alerts: Admins see every detection in one admin center.",
            "Quick recovery: Restore a site flagged by mistake with one click.",
            "Automatic action: Confirmed phishing pages are taken down at once.",
            "Built in: Security runs inside Power Pages with nothing to install."]},
        {"title": "Why It Matters", "body": "", "bullets": [
            "Always protected: Continuous scanning checks public sites around the clock.",  # says item 1 again
            "Faster response: Admins act on threats before visitors are tricked.",
            "Less downtime: Legitimate sites come back without waiting for support.",
            "Peace of mind: Security runs in the background while teams work.",
            "Visitor trust: People keep using your portal with confidence."]},
    ]
    llm, fake = _content([repeat, GOOD])
    [v] = llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert len(fake.calls) == 2
    assert 'section 2 item 1 says section 1 item 1 ("Continuous scanning") again' in fake.calls[1]["input"]
    assert v["graphic"]["sections"][0]["title"] == "The Challenges It Solves"  # the second answer was kept
