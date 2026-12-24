"""The content rules people change by talking (24 Dec 2026): settings with a default and a safe range, content-rule
notes the Content and Edit Agents follow, and the rules fixed in code. Anyone signed in may change the settings and the
content-rule notes; every change is in the Activity log. Edits are checked with the caption rules of a new post and
written once more when they break one."""
from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.llm.fake import text_response, tool_response
from app import activity
from app import content_rules as store_rules
from app.auth import CurrentUser, get_current_user
from app.db.models import AgentMessage, AgentNote, AuditLog, ContentSetting, Topic
from app.routers import assistant, content
from app.routers import content_rules as rules_router
from content_agent import llm_client as lc
from content_agent.edit_client import EditLLM, edit_caption_problems, is_length_problem
from content_agent.llm_client import ContentLLM, check_caption_house, check_graphic, check_hashtags, wording_problems
from content_agent.rules import DEFAULT_RULES, ContentRules, RuleValueError, StyleNote, check_value, value_text
from research_agent.config import AzureOpenAIConfig
from agent_fakes import ADA, JOY, MIA, agent_db, messages, new_chat, of_type, turn, use_model  # noqa: F401

CONFIG = AzureOpenAIConfig(endpoint="https://example.test", api_key="x", deployment="x", fallback_deployment=None,
                           reasoning_effort=None)
GRAPHIC = {"headline": "Phishing Detection for Power Pages", "cta_line": "Want safer portals? Talk to our experts."}
HOOK = "Fake login pages cost your customers more than a password."
BODY1 = ("Power Pages now scans your public sites around the clock for pages that copy a sign-in form. When it finds "
         "one, admins see the page, the reason and the time in one place, so they can act before visitors are tricked.")
BODY2 = ("Security teams spend less time chasing reports from customers and more time fixing the cause. Site owners "
         "can restore a clean version of a page with a single click, without waiting for a developer.")
CLOSE = "How do your teams spot a copied sign-in page on your sites today?"
CAPTION = f"{HOOK}\n\n{BODY1}\n\n{BODY2}\n\n{CLOSE}"  # 98 words, keeps every caption rule
NOTE = StyleNote(7, "No question openers", "Never open a caption with a question.")


def _words(n: int) -> str:
    return " ".join(["word"] * n)


# ---- the settings and their defaults ---------------------------------------------------------------------------------
def test_the_default_rules_are_the_numbers_posts_had_before_the_caption_length_aside():
    # The caption length (the user, 24 Dec 2026): at least 30 words, the bare minimum, and no most for now.
    assert DEFAULT_RULES.caption_words == (30, None) and DEFAULT_RULES.caption_target is None
    assert value_text("caption_words", DEFAULT_RULES.get("caption_words")) == "at least 30 words"
    assert (DEFAULT_RULES.hook_words, DEFAULT_RULES.hook_hard_max) == (12, 14)
    assert DEFAULT_RULES.items_asked == (5, 6) and DEFAULT_RULES.items_allowed == (4, 6)
    assert DEFAULT_RULES.body_paragraphs == (2, 3) and DEFAULT_RULES.hashtags == (3, 5)
    assert (lc.CAPTION_MIN_WORDS, lc.CAPTION_MAX_WORDS, lc.HOOK_HARD_MAX_WORDS, lc.ONE_PAGER_ITEMS) == (30, None, 14, (4, 6))
    assert edit_caption_problems(CAPTION, layout="one_pager", graphic=GRAPHIC) == []


def _prompt(rules: ContentRules = DEFAULT_RULES) -> str:
    return ContentLLM(CONFIG).build_instructions(
        industry="Retail", platform="LinkedIn", topic_name="Phishing detection", caption="c", short_brief="b",
        sources=[], tone_rules=None, voice_guide=None, version_count=1, layout="one_pager", rotation=0, rules=rules,
    )


def test_the_prompt_asks_for_what_the_settings_say():
    default = _prompt()
    assert "At least 30 words in all" in default and "with no upper limit: never fewer than 30." in default
    assert "Body: 2 to 3 short" in default
    assert "hashtags: 3 to 5 broad" in default and '"transformative journey"' in default
    assert "STYLE NOTES" not in default  # no content-rule notes: the prompt is as before
    rules = ContentRules(caption_words=(100, 150), hashtags=(2, 4), items_asked=(4, 6), style_notes=(NOTE,))
    changed = _prompt(rules)
    assert "105 to 130 words" in changed and "never fewer than 100" in changed and "hashtags: 2 to 4 broad" in changed
    assert "4 to 6 items in `bullets` (3 only when the sources truly give no fourth point" in changed
    assert "STYLE NOTES FROM MARKETING" in changed and "- No question openers: Never open a caption with a question." in changed
    assert changed.index("STYLE NOTES") < changed.index("For each version return:")


def test_the_checks_use_the_settings():
    seventy = f"{HOOK}\n\n{BODY1}\n\n{CLOSE}"  # 70 words: enough since 24 Dec 2026 (at least 30, no most)
    assert not any("words;" in p for p in check_caption_house(seventy, "one_pager"))
    assert any("needs at least 80" in p
               for p in check_caption_house(seventy, "one_pager", ContentRules(caption_words=(80, 130))))
    assert "caption is 12 words; it needs at least 30" in check_caption_house(HOOK + "\n\n" + "Read on.", "one_pager")
    ninety = CAPTION
    assert not any("words;" in p for p in check_caption_house(ninety, "one_pager"))
    stricter = ContentRules(caption_words=(100, 150))
    assert "caption is 98 words; it needs at least 100 (aim for 105 to 130)" in check_caption_house(ninety, "one_pager", stricter)
    assert check_hashtags(["#A", "#B"]) and not check_hashtags(["#A", "#B"], ContentRules(hashtags=(2, 4)))
    three = {"headline": "T", "subheadline": "A short line on the value", "intro": _words(25),
             "sections": [{"title": f"Heading {i}", "body": "", "bullets": [f"Item {j}: a short line {i}{j}." for j in range(3)]}
                          for i in (1, 2)], "cta_line": "Want it? Talk to our experts about it."}
    assert any("has 3 items; use 5 or 6" in p for p in check_graphic(three, "one_pager", []))
    assert any("has 3 items; use 4 to 6, or add" in p
               for p in check_graphic(three, "one_pager", [], ContentRules(items_asked=(4, 6))))


def test_the_words_we_avoid_can_be_added_and_removed():
    assert wording_problems("A game changer for cutting edge teams.", "caption") == [
        'caption contains the banned phrase "game-changer"', 'caption contains the banned phrase "cutting-edge"']
    mine = ContentRules(avoided_words=("synergy",))
    assert wording_problems("Real synergy, and a game-changer.", "caption", mine) == [
        'caption contains the banned phrase "synergy"']
    # The old company name is kept out whatever the list says.
    assert wording_problems("From Dynatech Consultancy.", "caption", ContentRules(avoided_words=())) == [
        'caption contains the banned phrase "dynatech consultancy"']


def test_a_value_outside_what_is_allowed_is_refused_saying_what_is():
    assert check_value("caption_words", {"min": 100, "max": 150}) == {"min": 100, "max": 150}
    assert check_value("caption_words", {"min": 30, "max": None}) == {"min": 30, "max": None}  # no most
    assert check_value("caption_words", {"min": 40, "max": 90, "no_max": True}) == {"min": 40, "max": None}
    assert store_rules.proposed_value(ContentRules(caption_words=(30, 150)), "caption_words", {"no_max": True}) == {
        "min": 30, "max": None}
    for key, value, says in [
        ("caption_words", {"min": 20, "max": 150}, "the fewest can be 30 to 200"),
        ("hashtags", {"min": 2, "max": None}, "the most must be a whole number"),
        ("caption_words", {"min": 100, "max": 110}, "the most can be 120 to 300"),
        ("hook_words", 25, "6 to 20 words"),
        ("items_asked", {"min": 5, "max": 7}, "the most can be 5 to 6"),
        ("versions_per_post", 0, "1 to 5 versions"),
        ("captions", 1, "no content setting called"),
    ]:
        with pytest.raises(RuleValueError, match=says):
            check_value(key, value)
    assert check_value("avoided_words", ["Synergy", "synergy", " best-in-class ", "best in class", ""]) == [
        "synergy", "best-in-class"]


# ---- the Edit Agent: the same caption rules, and one more answer when an edit breaks one -------------------------------
class _Answers:
    def __init__(self, answers: list[dict]):
        self.answers = [copy.deepcopy(a) for a in answers]
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        payload = self.answers.pop(0)
        item = SimpleNamespace(type="function_call", name=kwargs["tool_choice"]["name"], arguments=json.dumps(payload))
        return SimpleNamespace(output=[item])


def _para(text: str) -> dict:
    return {"caption": text, "hashtags": [], "image_text": "", "post_description": "", "citations": []}


def _edit(answers: list[dict], rules: ContentRules = DEFAULT_RULES, **kw):
    llm, fake, fixing = EditLLM(CONFIG), _Answers(answers), []
    llm._client = SimpleNamespace(responses=fake)
    out = llm.apply_edit(topic_name="Phishing detection", caption="c", short_brief="b", current_caption=CAPTION,
                         current_hashtags=["#PowerPages"], current_image_text="x", change_request="Make it punchier.",
                         sources=[], paragraph=2, rules=rules, layout="one_pager", graphic=GRAPHIC,
                         on_fixing=fixing.append, **kw)
    return out, fake, fixing


def test_an_edit_that_breaks_a_caption_rule_is_written_once_more():
    broken = BODY1.replace("Power Pages now scans", "This game-changer scans")
    out, fake, fixing = _edit([_para(broken), _para(BODY1.replace("now scans", "scans"))])
    assert fixing == [['caption contains the banned phrase "game-changer"']]
    assert len(fake.calls) == 2 and "breaks these rules:\n- caption contains the banned phrase" in fake.calls[1]["input"]
    assert "Write paragraph 2 again so the whole caption keeps them" in fake.calls[1]["input"]
    assert out["paragraph_text"] == BODY1.replace("now scans", "scans") and out["validation_warnings"] == []


def test_a_second_answer_that_is_worse_is_not_kept_and_what_is_still_broken_is_shown():
    broken = BODY1.replace("Power Pages now scans", "This game-changer scans")
    worse = "A cutting-edge, game-changer scan. 😀"
    out, fake, _ = _edit([_para(broken), _para(worse)])
    assert len(fake.calls) == 2 and out["paragraph_text"] == broken
    assert out["validation_warnings"] == ['caption contains the banned phrase "game-changer"']


def test_a_rule_the_caption_already_broke_is_no_reason_to_ask_again():
    # 98 words is short of a 100-word minimum before the edit too: the edit is kept, the length shown as To check.
    out, fake, fixing = _edit([_para(BODY1.replace("now scans", "scans"))], ContentRules(caption_words=(100, 150)))
    assert len(fake.calls) == 1 and fixing == []
    assert out["validation_warnings"] == ["caption is 97 words; it needs at least 100 (aim for 105 to 130)"]


def test_an_edit_is_never_written_again_for_its_length():
    # "Make paragraph 2 much shorter" (a live test, 24 Dec 2026): under a 90-word minimum now, and kept as asked, since
    # the person's request decides the length (the user, 24 Dec 2026); the length shows as To check.
    out, fake, fixing = _edit([_para("Power Pages now scans for copied sign-in pages.")], ContentRules(caption_words=(90, 140)))
    assert len(fake.calls) == 1 and fixing == []
    assert out["paragraph_text"] == "Power Pages now scans for copied sign-in pages."
    assert [p for p in out["validation_warnings"] if is_length_problem(p)] == [
        "caption is 65 words; it needs at least 90 (aim for 95 to 120)"]
    assert is_length_problem("caption has 7 paragraphs; use 3 to 5") and not is_length_problem("caption contains an emoji")


def test_the_edit_agent_is_given_the_settings_and_the_style_notes():
    _, default, _ = _edit([_para(BODY1.replace("now scans", "scans"))])
    assert ("the whole caption is at least 30 words, the hook and the close included, with no upper limit. When the "
            "change request asks for a shorter or longer caption, follow it, but never below 30 words.") in default.calls[0]["instructions"]
    _, fake, _ = _edit([_para(BODY1.replace("now scans", "scans"))],
                       ContentRules(caption_words=(90, 140), avoided_words=("synergy",), style_notes=(NOTE,)))
    instructions = fake.calls[0]["instructions"]
    assert "the whole caption is 95 to 120 words" in instructions and "stay between 90 and 140 words" in instructions
    assert 'Words we avoid: "synergy".' in instructions
    assert "STYLE NOTES FROM MARKETING" in instructions and "Never open a caption with a question." in instructions


# ---- stored settings, the routes and the Activity log ----------------------------------------------------------------
@pytest.fixture
def api(agent_db, monkeypatch):
    monkeypatch.setattr(rules_router, "get_session", agent_db)
    app = FastAPI()
    app.include_router(rules_router.router)
    app.include_router(assistant.router)
    who = {"person": JOY}

    def current_user():
        p = who["person"]
        return CurrentUser(id=p.id, email=f"{p.name.lower()}@example.test", name=p.name, role=p.role)

    app.dependency_overrides[get_current_user] = current_user
    client = TestClient(app)
    client.as_ = lambda person: (who.update(person=person), client)[1]
    return client


def _setting(view: dict, key: str) -> dict:
    return next(s for s in view["settings"] if s["key"] == key)


def test_anyone_can_change_a_setting_and_it_is_in_the_activity_log(api, agent_db):
    view = api.get("/content/rules").json()
    assert _setting(view, "caption_words")["value"] == {"min": 30, "max": None} and view["can_save"] is True
    assert _setting(view, "caption_words")["open_high"] is True and _setting(view, "hashtags")["open_high"] is False
    assert [f["title"] for f in view["fixed"]][:2] == ["Facts", "Names kept out"]

    r = api.put("/content/rules/caption_words", json={"value": {"min": 100}})  # Joy is a User
    assert r.status_code == 200
    changed = _setting(r.json(), "caption_words")
    assert changed["value"] == {"min": 100, "max": None} and changed["changed"] and changed["changed_by"] == "Joy"
    with agent_db() as s:
        assert store_rules.load_rules(s).caption_words == (100, None)
        row = s.query(AuditLog).filter_by(action="content_setting_changed").one()
        assert row.user_id == JOY.id and row.details["old"] == "at least 30 words" and row.details["new"] == "at least 100 words"
        assert activity.describe(row.action, row.details) == "Changed a content rule: Caption length"
        assert activity._extra(row.action, row.details) == ["at least 30 words \u2192 at least 100 words"]
        assert activity.kind_of(row.action) == "note"

    capped = api.put("/content/rules/caption_words", json={"value": {"min": 100, "max": 160}})
    assert _setting(capped.json(), "caption_words")["value"] == {"min": 100, "max": 160}
    open_again = api.put("/content/rules/caption_words", json={"value": {"min": 100, "no_max": True}})
    assert _setting(open_again.json(), "caption_words")["value"] == {"min": 100, "max": None}

    bad = api.put("/content/rules/hook_words", json={"value": 30})
    assert bad.status_code == 400 and "6 to 20 words" in bad.json()["detail"]

    words = api.put("/content/rules/avoided_words", json={"add": ["Synergy"], "remove": ["revolutionise"]})
    assert words.status_code == 200
    with agent_db() as s:
        rules = store_rules.load_rules(s)
        assert "synergy" in rules.avoided_words and "revolutionise" not in rules.avoided_words
        row = s.query(AuditLog).filter_by(entity_id="avoided_words").one()
        assert (row.details["added"], row.details["removed"]) == (["synergy"], ["revolutionise"])

    back = api.delete("/content/rules/caption_words")
    assert back.status_code == 200 and _setting(back.json(), "caption_words")["changed"] is False
    with agent_db() as s:
        assert s.get(ContentSetting, "caption_words") is None
        reset = s.query(AuditLog).filter_by(entity_id="caption_words").order_by(AuditLog.id.desc()).first()
        assert activity.describe(reset.action, reset.details) == "Reset a content rule to its default: Caption length"


def test_a_value_equal_to_the_default_keeps_no_row(agent_db):
    with agent_db() as s:
        store_rules.set_setting(s, "hook_words", 15, user_id=ADA.id)
    with agent_db() as s:
        assert store_rules.set_setting(s, "hook_words", 12, user_id=ADA.id) == (15, 12)
    with agent_db() as s:
        assert s.query(ContentSetting).count() == 0 and s.query(AuditLog).count() == 2
        assert store_rules.set_setting(s, "hook_words", 12, user_id=ADA.id) == (12, 12)  # no change, no row
        assert s.query(AuditLog).count() == 2


def test_without_the_table_every_setting_is_its_default(agent_db, monkeypatch):
    monkeypatch.setattr(store_rules, "table_ready", lambda session: False)
    with agent_db() as s:
        assert store_rules.load_rules(s).caption_words == (30, None)
        with pytest.raises(RuleValueError, match="hasn't been created"):
            store_rules.set_setting(s, "hook_words", 15, user_id=ADA.id)


def test_versions_per_post_comes_from_the_setting(agent_db, monkeypatch):
    monkeypatch.delenv("CONTENT_VERSIONS_PER_POST", raising=False)
    assert content.get_content_config()["default_versions_per_post"] == 1
    with agent_db() as s:
        store_rules.set_setting(s, "versions_per_post", 3, user_id=ADA.id)
    assert content.get_content_config()["default_versions_per_post"] == 3


def test_new_posts_get_the_rules_and_the_style_notes(agent_db, monkeypatch):
    seen = {}

    class FakeContent:
        def __init__(self, config):
            pass

        def generate_versions(self, **kw):
            seen.update(kw)
            return []

    monkeypatch.setattr(content, "ContentLLM", FakeContent)
    with agent_db() as s:
        topic = Topic(industry_id=1, topic_name="Phishing detection", caption="c", short_brief="b",
                      source_type="blog", source_link="https://ms.example/p", score=8)
        s.add(topic)
        s.add(AgentNote(kind="content_rule", title="No question openers", content="Never open with a question.",
                        status="active"))
        s.flush()
        topic_id = topic.id
        store_rules.set_setting(s, "caption_words", {"min": 100, "max": 150}, user_id=ADA.id)
    content._run_content_llm(topic_id, "LinkedIn", 1, content.load_config())
    rules = seen["rules"]
    assert rules.caption_words == (100, 150) and [n.title for n in rules.style_notes] == ["No question openers"]


# ---- content-rule notes: anyone may change them -----------------------------------------------------------------------
def test_anyone_can_change_a_content_rule_but_other_notes_keep_their_rights(api, agent_db):
    rule = api.post("/assistant/notes", json={"kind": "content_rule", "title": "Short closings",
                                               "content": "End with one short line."}).json()
    other = api.as_(MIA).post("/assistant/notes", json={"kind": "rule", "title": "No AWS",
                                                         "content": "Never mention AWS."}).json()
    joy = api.as_(JOY)
    assert joy.patch(f"/assistant/notes/{rule['id']}", json={"content": "End with one short question."}).status_code == 200
    assert joy.patch(f"/assistant/notes/{rule['id']}", json={"kind": "rule"}).status_code == 403  # stays a content rule
    assert joy.patch(f"/assistant/notes/{other['id']}", json={"content": "x"}).status_code == 403
    assert joy.patch(f"/assistant/notes/{rule['id']}", json={"status": "archived"}).status_code == 200
    with agent_db() as s:
        assert s.get(AgentNote, rule["id"]).status == "archived"


def test_the_notebook_holds_twenty_content_rules_at_most(api, agent_db):
    with agent_db() as s:
        s.add_all([AgentNote(kind="content_rule", title=f"Rule {i}", content="x", status="active") for i in range(20)])
    r = api.post("/assistant/notes", json={"kind": "content_rule", "title": "One more", "content": "y"})
    assert r.status_code == 400 and "20 content rules at most" in r.json()["detail"]


# ---- the Assistant ---------------------------------------------------------------------------------------------------
def test_the_assistant_changes_a_setting_only_after_go_ahead(agent_db):
    use_model(
        tool_response(("change_content_setting", {"key": "caption_words", "min": 100})),
        text_response("Captions now need at least 100 words."),
    )
    chat = new_chat(agent_db, JOY)
    events = turn(chat, JOY, text="From now on captions should be at least 100 words")
    card = of_type(events, "confirm")[0]["confirm"]
    assert card["title"] == "Change a content rule?"
    assert card["lines"][0] == "Caption length: at least 30 words \u2192 at least 100 words"
    with agent_db() as s:
        assert s.query(ContentSetting).count() == 0  # nothing saved yet
        first = s.query(AgentMessage).filter_by(conversation_id=chat, role="user").first()
        assert "# Content settings" in first.meta["context_state"] and "Caption length: at least 30 words" in first.meta["context_state"]

    events = turn(chat, JOY, approved=True)
    assert of_type(events, "run_completed")[0]["status"] == "done"
    assert any(e.get("setting") == "caption_words" for e in of_type(events, "notebook_updated"))
    with agent_db() as s:
        assert store_rules.load_rules(s).caption_words == (100, None)
        row = s.query(AuditLog).filter_by(action="content_setting_changed").one()
        assert row.details["by"] == "assistant" and activity.by_assistant(row.details)
        assert activity.describe(row.action, row.details).endswith("(by the Assistant)")


def test_the_assistant_is_told_what_is_allowed(agent_db):
    from agent.tools.content_rules import _proposal

    refused = _proposal({"key": "hook_words", "value": 40})
    assert refused.is_error and "6 to 20 words" in refused.content[0]["text"]
