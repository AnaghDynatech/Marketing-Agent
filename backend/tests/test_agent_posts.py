"""The Assistant's post actions (agent/tools/posts.py, Phase 2): making a post after the person's go-ahead, editing,
regenerating, hashtags, checking a version, submitting for review; the Activity log marking what the Assistant did;
and the content pipeline's token usage counted in the reply's totals. The writer and the editor are fakes: no network.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from agent import turns
from agent.acting import acting
from agent.llm.fake import text_response, tool_response
from agent.tools import registry
from agent.tools.posts import caption_change
from agent.tools.registry import ConfirmPreview, ToolContext, execute_tool
from app import activity
from app.db.models import (
    AgentMessage, AgentRun, AgentTraceEvent, ApprovalRequest, AuditLog, Notification, Post, PostPlatform, PostVersion,
    Topic,
)
from app.routers import content
from content_agent import citations as cites
from content_agent import post_check, progress
from content_agent import usage as usage_log
from content_agent import validation
from content_agent.llm_client import word_count
from agent.context import PathMessage, edit_choice
from agent_fakes import ADA, JOY, MIA, agent_db, messages, new_chat, of_type, text_of, turn, use_model  # noqa: F401

CAPTION = (
    "Copilot in Business Central now drafts sales emails from the customer's open quotes.\n\n"
    "Sales teams answer faster because the first draft is already there.\n\n"
    "Which reply would you hand to Copilot first?"
)
SIMPLER = "Replies go out sooner, because Copilot writes the first draft."  # the fake editor's new paragraph
GRAPHIC = {"headline": "Copilot drafts your sales emails",
           "sections": [{"title": "Faster replies", "body": "Drafts from open quotes.", "bullets": ["Less typing"]}]}


def response(model: str, tokens_in: int, tokens_out: int, cached: int = 0) -> SimpleNamespace:
    """A model response as the openai SDK gives it, for the usage counter."""
    usage = SimpleNamespace(input_tokens=tokens_in, output_tokens=tokens_out,
                            input_tokens_details=SimpleNamespace(cached_tokens=cached))
    return SimpleNamespace(model=model, usage=usage)


def written(n: int, **change) -> dict:
    v = {
        "caption": CAPTION.replace("Copilot", f"Copilot (take {n})", 1), "hashtags": ["#BusinessCentral", "#Copilot", "#ERP"],
        "image_text": "Copilot drafts your sales emails", "post_description": "Question close.", "facts_used": [],
        "unsupported_snippets": [], "grounding_warning": False, "validation_warnings": [], "layout": "one_pager",
        "graphic": GRAPHIC, "missing_info": [], "visual_direction": {}, "source_status": "ok",
    }
    v.update(change)
    return v


@pytest.fixture
def pipeline(agent_db, monkeypatch):
    """The Content and Edit agents replaced by fakes that report token usage the way the real ones do."""
    seen: dict[str, list] = {"write": [], "edit": []}

    def write(topic_id, platform_name, version_count, config, layout="auto", existing_versions=None, post_id=None,
              reference_files=None, angle=None):
        seen["write"].append({"topic_id": topic_id, "count": version_count, "existing": existing_versions,
                              "post_id": post_id, "files": reference_files, **({"angle": angle} if angle else {})})
        usage_log.record(response("gpt-content", 1200, 300, 200), "content")
        progress.step("write", "Writing the caption")
        progress.note("7 points to choose from")
        return [written(i + 1) for i in range(version_count)], 1, 1

    class FakeEdit:
        def __init__(self, config):
            pass

        def apply_edit(self, **kw):
            seen["edit"].append(kw)
            usage_log.record(response("gpt-edit", 500, 100), "edit")
            k = kw.get("paragraph")
            caption = (validation.replace_paragraph(kw["current_caption"], k, SIMPLER) if k
                       else "Shorter: " + kw["current_caption"])
            if kw.get("on_draft"):  # the real editor streams its words while it writes them
                words = SIMPLER if k else caption
                kw["on_draft"](words[:12], False)
                kw["on_draft"](words, True)
            sources = seen.get("sources")  # a test sets them to have the edit cite its new line
            return {
                "caption": caption, "hashtags": kw["current_hashtags"],
                "image_text": kw["current_image_text"], "post_description": "Shorter.", "facts_used": [],
                "unsupported_snippets": [], "grounding_warning": False,
                "validation_warnings": list(seen.get("warnings") or []),  # a test sets them
                "paragraph_text": SIMPLER if k else None, "citation_sources": sources,
                "citations": cites.for_lines([{"text": SIMPLER, "support": [], "claimed": False}],
                                             cites.caption_lines(caption)) if sources else None,
            }

    monkeypatch.setattr(content, "_run_content_llm", write)
    monkeypatch.setattr(content, "EditLLM", FakeEdit)
    return seen


def add_topic(get_session, name="Copilot drafts sales emails in Business Central") -> int:
    with get_session() as s:
        t = Topic(industry_id=1, topic_name=name, caption="Copilot drafts sales emails.", short_brief="What it does.",
                  source_type="blog", source_link="https://ms.example/copilot", score=8)
        s.add(t)
        s.flush()
        return t.id


def add_post(get_session, topic_id: int, status: str = "Drafting", versions: int = 2, **version) -> int:
    with get_session() as s:
        post = Post(owner_id=JOY.id, industry_id=1, topic_id=topic_id, status=status)
        s.add(post)
        s.flush()
        s.add(PostPlatform(post_id=post.id, platform_id=1, status=status))
        for n in range(1, versions + 1):
            v = written(n, **version)
            s.add(PostVersion(
                post_id=post.id, platform_id=1, version_number=n, caption=v["caption"], hashtags=v["hashtags"],
                image_text=v["image_text"], layout=v["layout"], graphic=v["graphic"],
                grounding_warning=v["grounding_warning"], unsupported_snippets=v["unsupported_snippets"],
                source_status=v["source_status"],
            ))
        return post.id


def ctx_for(person=JOY, chat: int = 7) -> ToolContext:
    return ToolContext(conversation_id=chat, user_id=person.id, user_name=person.name, user_role=person.role,
                       user_email=f"{person.name.lower()}@dynatechconsultancy.com")


def act(name: str, args: dict, person=JOY, chat: int = 7):
    """Run a tool as the Assistant does (agent/acting.py): (outcome, its text, the pipeline calls it made)."""
    ctx = ctx_for(person, chat)
    with acting(ctx) as calls:
        out = execute_tool(ctx, {"id": "t1", "name": name, "input": args})
    return out, out.content[0]["text"], calls


def preview(name: str, args: dict, person=JOY):
    return registry.confirm_preview(ctx_for(person), {"id": "t1", "name": name, "input": args})


# ---------------------------------------------------------------------------
# making a post


def test_making_a_post_waits_for_go_ahead_then_runs_in_the_next_reply(agent_db, pipeline):
    topic = add_topic(agent_db)
    model = use_model(
        tool_response(("generate_post", {"topic_id": topic, "version_count": 2})),
        tool_response(("check_post", {"post_id": 1, "version_number": 1})),
        text_response("Post 1 is ready to look at."),
    )
    chat = new_chat(agent_db, JOY)

    events = turn(chat, JOY, text="Make a post about the Copilot topic")
    assert of_type(events, "run_completed")[0]["status"] == "waiting_user"
    card = of_type(events, "confirm")[0]["confirm"]
    assert card["title"] == "Make a post from this topic?" and card["name"] == "generate_post"
    assert "Copilot drafts sales emails in Business Central" in card["lines"][0] and card["warnings"] == []
    assert of_type(events, "tool_call") == [] and pipeline["write"] == []  # nothing made yet
    with agent_db() as s:
        assert s.query(Post).count() == 0

    events = turn(chat, JOY, approved=True)
    assert of_type(events, "run_completed")[0]["status"] == "done"
    first = of_type(events, "tool_call")[0]
    assert first["key"].endswith("a") and first["name"] == "generate_post"
    made = of_type(events, "card")[0]["card"]
    assert made == {"kind": "post", "action": "made", "post_id": 1, "title": "Copilot drafts sales emails in Business Central",
                    "status": "Drafting", "version_number": None, "versions": 2}
    assert [e["name"] for e in of_type(events, "tool_result")] == ["generate_post", "check_post"]
    assert pipeline["write"] == [{"topic_id": topic, "count": 2, "existing": None, "post_id": None, "files": None}]
    # the model reads the result where the placeholder was
    result = model.calls[1]["messages"][-1].content[0]
    assert result["type"] == "tool_result" and "pending" not in result
    assert result["content"][0]["text"].startswith("Made post 1 from topic")

    tool_msg = [m for m in messages(agent_db, chat) if m.role == "tool"][0]
    assert tool_msg.status == "complete"
    assert tool_msg.meta["confirm"]["decision"] == "approved" and tool_msg.meta["confirm"]["ran"] is True
    assert tool_msg.meta["cards"] == [made]
    assert tool_msg.meta["tools"][first["tool_use_id"]]["ok"] is True

    with agent_db() as s:
        assert s.query(PostVersion).filter_by(post_id=1).count() == 2
        assert s.get(Post, 1).owner_id == JOY.id
        row = s.query(AuditLog).filter_by(action="content_generate").one()
        assert row.user_id == JOY.id and row.details["via"] == "assistant" and row.details["chat_id"] == chat
        run = s.query(AgentRun).order_by(AgentRun.id.desc()).first()
        # two model steps (100 in, 20 out each) and the writer's call (1200 in, 300 out, 200 cached)
        assert (run.input_tokens, run.output_tokens, run.cached_tokens, run.steps) == (1400, 340, 200, 2)
        trace = s.query(AgentTraceEvent).filter_by(run_id=run.id, type="tool_llm").one()
        assert (trace.name, trace.input_tokens, trace.output_tokens) == ("gpt-content", 1200, 300)
        assert trace.data == {"tool": "generate_post", "tool_use_id": first["tool_use_id"], "purpose": "content",
                              "cached_tokens": 200}
    run_done = of_type(events, "run_completed")[0]["usage"]
    assert run_done["input_tokens"] == 1400


def test_the_card_warns_when_the_topic_already_has_a_post(agent_db, pipeline):
    topic = add_topic(agent_db)
    add_post(agent_db, topic)
    card = preview("generate_post", {"topic_id": topic, "version_count": 2})
    assert isinstance(card, ConfirmPreview)
    assert card.warnings == ["This topic already has post 1 (Drafting); this makes another one."]
    assert "2 versions to choose from" in card.lines[1]


def test_the_content_agents_steps_show_live_and_stay_with_the_chat(agent_db, pipeline):
    topic = add_topic(agent_db)
    use_model(tool_response(("generate_post", {"topic_id": topic})), text_response("Done."))
    chat = new_chat(agent_db)
    turn(chat, text="Make a post")
    events = turn(chat, approved=True)
    call = of_type(events, "tool_call")[0]["tool_use_id"]
    assert [(e["text"], e["tool_use_id"]) for e in of_type(events, "progress")] == [
        ("Writing the caption", call), ("Saving the post", call)]
    assert [e["note"] for e in of_type(events, "progress_note")] == ["7 points to choose from"]
    kept = next(m for m in messages(agent_db, chat) if m.role == "tool").meta["tools"][call]
    assert kept["steps"] == [{"text": "Writing the caption", "note": "7 points to choose from"},
                             {"text": "Saving the post"}]
    assert kept["summary"].endswith("with 1 version")


def test_a_post_has_one_version_unless_more_are_asked_for(agent_db, pipeline):
    topic = add_topic(agent_db)
    card = preview("generate_post", {"topic_id": topic})
    assert card.lines[1] == "A one-page explainer post for LinkedIn, 1 version"
    out, text, _ = act("generate_post", {"topic_id": topic})
    assert not out.is_error and pipeline["write"][0]["count"] == 1
    assert "with 1 version(s)" in text and 'in that version itself (save_as "current"; no need to ask)' in text


def test_an_unknown_topic_goes_back_to_the_model_without_a_card(agent_db, pipeline):
    model = use_model(tool_response(("generate_post", {"topic_id": 99})), text_response("That topic doesn't exist."))
    events = turn(new_chat(agent_db), text="Make a post about topic 99")
    assert of_type(events, "confirm") == [] and of_type(events, "run_completed")[0]["status"] == "done"
    sent = model.calls[1]["messages"][-1].content[0]
    assert sent["is_error"] is True and "There is no topic 99" in sent["content"][0]["text"]


def test_not_now_makes_nothing_and_the_model_is_told(agent_db, pipeline):
    topic = add_topic(agent_db)
    model = use_model(tool_response(("generate_post", {"topic_id": topic})), text_response("OK, I won't."))
    chat = new_chat(agent_db)
    turn(chat, text="Make a post")
    events = turn(chat, approved=False)
    assert of_type(events, "tool_call") == [] and pipeline["write"] == []
    told = model.calls[1]["messages"][-1].content[0]["content"][0]["text"]
    assert told == turns.DECLINED and "don't propose it again" in told
    tool_msg = [m for m in messages(agent_db, chat) if m.role == "tool"][0]
    assert tool_msg.status == "complete" and tool_msg.meta["confirm"]["decision"] == "declined"
    with agent_db() as s:
        assert s.query(Post).count() == 0


def test_a_failed_write_is_an_error_result(agent_db, monkeypatch):
    topic = add_topic(agent_db)

    def fail(*a, **k):
        raise content._ContentGenerationError("content generation failed: the model timed out")

    monkeypatch.setattr(content, "_run_content_llm", fail)
    out, text, _ = act("generate_post", {"topic_id": topic})
    assert out.is_error and text == "The post could not be made: content generation failed: the model timed out"


# ---------------------------------------------------------------------------
# changing a version


def test_edit_makes_a_new_version_and_leaves_the_old_one(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    out, text, calls = act("edit_post", {"post_id": post, "version_number": 1, "change_request": "Make it shorter",
                                         "save_as": "new"})
    assert not out.is_error and out.summary == f"Made version 3 of post {post}"
    assert "the new one is version 3" in text and "Shorter: Copilot (take 1)" in text
    first = validation.paragraphs(written(1)["caption"])[0]
    assert out.cards == [{"kind": "post", "action": "changed", "post_id": post,
                          "title": "Copilot drafts sales emails in Business Central", "status": "Drafting",
                          "version_number": 3, "versions": 3,
                          # before and after: the changed paragraph, then the two unchanged ones counted
                          "change": {"paragraph": None, "parts": [
                              {"kind": "removed", "text": first}, {"kind": "added", "text": "Shorter: " + first},
                              {"kind": "same", "count": 2}]}}]
    assert pipeline["edit"][0]["change_request"] == "Make it shorter"
    assert calls == [{"purpose": "edit", "model": "gpt-edit", "input_tokens": 500, "output_tokens": 100,
                      "cached_tokens": 0}]
    with agent_db() as s:
        v1 = s.query(PostVersion).filter_by(post_id=post, version_number=1).one()
        assert v1.caption.startswith("Copilot (take 1)")  # untouched
        row = s.query(AuditLog).filter_by(action="content_edit_ai").one()
        assert row.details["via"] == "assistant"


def test_an_edit_in_the_version_itself_keeps_it_and_its_image(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    with agent_db() as s:
        s.query(PostVersion).filter_by(post_id=post, version_number=1).update({PostVersion.image_link: "img/v1.png"})
    out, text, _ = act("edit_post", {"post_id": post, "version_number": 1, "change_request": "Make it shorter",
                                     "save_as": "current"})
    assert not out.is_error and out.summary == f"Changed version 1 of post {post}"
    assert "was changed itself; no new version was made (the post has 2)" in text
    assert out.cards[0]["action"] == "edited" and out.cards[0]["version_number"] == 1 and out.cards[0]["versions"] == 2
    with agent_db() as s:
        assert s.query(PostVersion).filter_by(post_id=post).count() == 2
        v1 = s.query(PostVersion).filter_by(post_id=post, version_number=1).one()
        assert v1.caption.startswith("Shorter: Copilot (take 1)") and v1.image_link == "img/v1.png"
        row = s.query(AuditLog).filter_by(action="content_edit_ai").one()
        assert row.details["in_place"] is True and row.details["source_version"] == 1
        assert activity.describe(row.action, row.details) == "Edited a post with AI (in the same version) (by the Assistant)"


@pytest.mark.parametrize("lock", ["chosen", "approved", "in review"])
def test_a_locked_version_is_not_changed_itself_and_the_model_asks(agent_db, pipeline, lock):
    post = add_post(agent_db, add_topic(agent_db))
    with agent_db() as s:
        if lock == "in review":
            s.add(ApprovalRequest(post_id=post, platform_id=1, version_number=1, status="pending", requested_by_id=JOY.id))
        else:
            column = PostVersion.is_chosen if lock == "chosen" else PostVersion.is_approved
            s.query(PostVersion).filter_by(post_id=post, version_number=1).update({column: True})
    out, text, _ = act("edit_post", {"post_id": post, "version_number": 1, "change_request": "Shorter",
                                     "save_as": "current"})
    assert out.is_error and text.startswith(f"Version 1 of post {post} can't be changed itself: This version is")
    assert "ask whether to save the change as a new version" in text and "Don't make a new version" in text
    assert pipeline["edit"] == []  # refused before the Edit agent runs
    with agent_db() as s:
        assert s.query(PostVersion).filter_by(post_id=post).count() == 2


def test_the_content_page_can_change_a_version_in_place_but_not_with_a_new_image(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    with pytest.raises(content.HTTPException) as e:
        content.edit_version_ai(post, content.EditVersionAIRequest(
            platform="LinkedIn", version_number=1, change_request="Shorter", in_place=True, regenerate_image=True,
        ), SimpleNamespace(id=JOY.id))
    assert e.value.status_code == 400 and "keeps its image" in e.value.detail


# ---------------------------------------------------------------------------
# changing one paragraph (the person names it, or points at it in the Assistant page's work panel)


def test_one_paragraph_changes_and_the_rest_stays_word_for_word(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    before = validation.paragraphs(written(1)["caption"])
    out, text, _ = act("edit_post", {"post_id": post, "version_number": 1, "change_request": "Make it easier",
                                     "paragraph": 2, "save_as": "current"})
    assert not out.is_error and out.summary == f"Changed version 1 of post {post}"
    assert text.startswith(
        "Changed paragraph 2 of version 1 only: “Make it easier”. The other paragraphs, the hashtags and the text "
        f"on the image are as they were. Paragraph 2 now reads: “{SIMPLER}”. It went from {word_count(before[1])} to "
        f"{word_count(SIMPLER)} words, and the caption from {word_count(written(1)['caption'])} to "
    )
    assert ": say so as it is. When you check it, fix only this paragraph" in text
    assert f"[1] {before[0]}\n[2] {SIMPLER}\n[3] {before[2]}" in text  # the caption, numbered
    assert pipeline["edit"][0]["paragraph"] == 2
    with agent_db() as s:
        v1 = s.query(PostVersion).filter_by(post_id=post, version_number=1).one()
        assert validation.paragraphs(v1.caption) == [before[0], SIMPLER, before[2]]
        assert v1.hashtags == written(1)["hashtags"] and s.query(PostVersion).filter_by(post_id=post).count() == 2
        row = s.query(AuditLog).filter_by(action="content_edit_ai").one()
        assert row.details["paragraph"] == 2 and row.details["in_place"] is True
        assert activity.describe(row.action, row.details) == (
            "Edited a post with AI (paragraph 2, in the same version) (by the Assistant)"
        )
    label = registry.TOOLS["edit_post"].label
    assert label({"post_id": post, "version_number": 1, "paragraph": 2}) == f"Editing paragraph 2 of version 1 (post {post})"


def test_an_edit_says_its_length_is_the_persons_and_is_not_changed_back(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    pipeline["warnings"] = ["caption is 25 words; it needs at least 30", "caption contains an emoji"]
    _, text, _ = act("edit_post", {"post_id": post, "version_number": 1, "change_request": "Much shorter",
                                   "save_as": "current"})
    assert f"The caption went from {word_count(written(1)['caption'])} to " in text
    assert ("Its length is as this edit wrote it (caption is 25 words; it needs at least 30): an edit is never written "
            "again for its length, since the person's request decides it. Don't change it back on your own") in text


def test_the_assistant_fixes_a_version_at_most_twice_in_one_reply(agent_db, pipeline):
    """A live test (24 Dec 2026) saw seven rounds of the Assistant's own fixes: after the third check of a version in
    one reply, edit_post and set_hashtags leave it as it is."""
    post = add_post(agent_db, add_topic(agent_db))
    ctx = ctx_for()

    def run(name: str, args: dict, context: ToolContext = ctx):
        with acting(context):
            out = execute_tool(context, {"id": "t1", "name": name, "input": args})
        return out, out.content[0]["text"]

    check = {"post_id": post, "version_number": 1}
    edit = {**check, "change_request": "Plainer words", "save_as": "current"}
    for _ in range(2):
        run("check_post", check)
        assert run("edit_post", edit)[0].summary == f"Changed version 1 of post {post}"
    _, text = run("check_post", check)
    assert "Don't change version 1 again in this reply: you have checked it 3 times" in text
    out, text = run("edit_post", edit)
    assert not out.is_error and out.summary == "Left as it is" and text.startswith("Not changed: you have checked version 1")
    tags = {**check, "hashtags": ["#A", "#B", "#C"], "save_as": "current"}
    assert run("set_hashtags", tags)[0].summary == "Left as it is"
    assert len(pipeline["edit"]) == 2
    # Another version, and the next reply (a new context), may still change.
    assert run("edit_post", {**edit, "version_number": 2})[0].summary == f"Changed version 2 of post {post}"
    assert run("edit_post", edit, ctx_for())[0].summary == f"Changed version 1 of post {post}"


def test_the_card_shows_the_paragraph_before_and_after(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    before = validation.paragraphs(written(1)["caption"])
    out, _, _ = act("edit_post", {"post_id": post, "version_number": 1, "change_request": "Make it easier",
                                  "paragraph": 2, "save_as": "current"})
    assert out.cards[0]["change"] == {"paragraph": 2, "parts": [
        {"kind": "same", "count": 1}, {"kind": "removed", "text": before[1]}, {"kind": "added", "text": SIMPLER},
        {"kind": "same", "count": 1}]}


def test_the_before_and_after_counts_unchanged_paragraphs_and_shows_new_hashtags():
    before = {"caption": "A\n\nB\n\nC\n\nD", "hashtags": ["#One"]}
    after = {"caption": "A\n\nB2\n\nC\n\nD\n\nE", "hashtags": ["#One", "#Two"]}
    assert caption_change(before, after) == {
        "paragraph": None,
        "parts": [{"kind": "same", "count": 1}, {"kind": "removed", "text": "B"}, {"kind": "added", "text": "B2"},
                  {"kind": "same", "count": 2}, {"kind": "added", "text": "E"}],
        "hashtags": {"before": ["#One"], "after": ["#One", "#Two"]},
    }
    assert caption_change(before, dict(before)) is None  # nothing changed: no before and after
    assert caption_change(None, after) is None


def test_the_edit_is_shown_live_on_its_row_while_it_is_written(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    use_model(
        tool_response(("edit_post", {"post_id": post, "version_number": 1, "change_request": "Easier",
                                     "paragraph": 2, "save_as": "current"})),
        text_response("Done: paragraph 2 is easier."),
    )
    events = turn(new_chat(agent_db), text="Make paragraph 2 of version 1 easier, in the same version")
    call = of_type(events, "tool_call")[0]
    drafts = of_type(events, "draft")
    assert [(d["text"], d["done"]) for d in drafts] == [("", False), (SIMPLER[:12], False), (SIMPLER, True)]
    for d in drafts:  # on the call's own row, and where it lands in the post
        assert (d["key"], d["tool_use_id"]) == (call["key"], call["tool_use_id"])
        assert (d["post_id"], d["version_number"], d["paragraph"], d["new_version"]) == (post, 1, 2, False)
    order = [e["type"] for e in events if e["type"] in ("tool_call", "draft", "card", "tool_result")]
    assert order == ["tool_call", "draft", "draft", "draft", "card", "tool_result"]
    assert of_type(events, "card")[0]["card"]["change"]["parts"][2] == {"kind": "added", "text": SIMPLER}


def test_one_paragraph_changed_as_a_new_version(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    out, text, _ = act("edit_post", {"post_id": post, "version_number": 1, "change_request": "Easier",
                                     "paragraph": 3, "save_as": "new"})
    assert not out.is_error and out.summary == f"Made version 3 of post {post}"
    assert f"Paragraph 3 now reads: “{SIMPLER}”" in text
    with agent_db() as s:
        v1, v3 = (s.query(PostVersion).filter_by(post_id=post, version_number=n).one() for n in (1, 3))
        assert validation.paragraphs(v3.caption) == validation.paragraphs(v1.caption)[:2] + [SIMPLER]
        details = s.query(AuditLog).filter_by(action="content_edit_ai").one().details
        assert details["paragraph"] == 3 and details["new_version"] == 3
        assert activity.describe("content_edit_ai", details) == "Edited a post with AI (paragraph 3) (by the Assistant)"


def test_a_paragraph_that_is_not_there_is_refused_before_the_editor(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    out, text, _ = act("edit_post", {"post_id": post, "version_number": 1, "change_request": "Easier",
                                     "paragraph": 7, "save_as": "current"})
    assert out.is_error and text == (
        f"Version 1 of post {post} has 3 paragraphs ([1] is the first line): there is no paragraph 7. read_post shows "
        "them numbered."
    )
    with pytest.raises(content.HTTPException) as e:  # the Content page's route checks it too
        content.edit_version_ai(post, content.EditVersionAIRequest(
            platform="LinkedIn", version_number=1, change_request="Easier", paragraph=4,
        ), SimpleNamespace(id=JOY.id))
    assert e.value.status_code == 400
    assert e.value.detail == "Version 1 has 3 paragraphs (counted from the first line): there is no paragraph 4."
    assert pipeline["edit"] == []


def test_a_paragraph_change_keeps_where_the_other_lines_come_from(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db), versions=1)
    sources = [{"source": "Microsoft", "title": "Copilot", "url": "https://ms.example/copilot", "published": None,
                "is_primary": True, "read": True}]
    with agent_db() as s:
        v = s.query(PostVersion).filter_by(post_id=post, version_number=1).one()
        version_id = v.id
        content._save_citations(s, v, JOY.id, sources, [
            {"part": "caption", "label": "Caption", "text": t, "status": "sourced",
             "support": [{"source": 1, "quote": "drafts sales emails"}]} for _, _, t in cites.caption_lines(v.caption)
        ])
    pipeline["sources"] = sources
    out, _, _ = act("edit_post", {"post_id": post, "version_number": 1, "change_request": "Easier", "paragraph": 2,
                                  "save_as": "current"})
    assert not out.is_error
    with agent_db() as s:
        record = content._citation_records(s, [version_id])[version_id]
    first, _, last = validation.paragraphs(written(1)["caption"])
    assert [(c["text"], c["status"]) for c in record["citations"] if c["part"] == "caption"] == [
        (first, "sourced"), (SIMPLER, "own_words"), (last, "sourced")
    ]


def test_captions_are_shown_with_numbered_paragraphs(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db), versions=1)
    first, second, third = validation.paragraphs(written(1)["caption"])
    numbered = f"Caption, by paragraph ([1] is the first line; every block counts):\n[1] {first}\n[2] {second}\n[3] {third}"
    assert numbered in act("read_post", {"post_id": post})[1]
    assert numbered.replace(first, "Shorter: " + first) in act(
        "edit_post", {"post_id": post, "version_number": 1, "change_request": "Shorter", "save_as": "current"}
    )[1]


def test_the_chat_remembers_how_changes_are_saved():
    def call(name="edit_post", **args):
        return PathMessage(id=1, parent_id=None, role="assistant",
                           content=[{"type": "tool_use", "id": "t", "name": name, "input": args}])

    def tool(**meta):
        return PathMessage(id=3, parent_id=None, role="tool", content=[], meta=meta)

    person = PathMessage(id=2, parent_id=None, role="user", content=[{"type": "text", "text": "Shorter"}])
    answer = tool(answers={"Change version 1 itself, or save it as a new version?": "Change version 1 itself"})
    check = call("check_post", post_id=1, version_number=1)
    made = call("generate_post", topic_id=1)
    assert edit_choice([]) is None and edit_choice([person]) is None
    assert edit_choice([person, call(save_as="current")]) == "current"
    assert edit_choice([person, call(save_as="current"), person, call(save_as="new")]) == "new"  # said otherwise
    # A change the person asked for counts even when the model marks it remember false (as gpt-5-mini did, 23 Dec).
    assert edit_choice([person, check, call(save_as="new"), answer, call(save_as="current", remember=False)]) == "current"
    assert edit_choice([person, call("set_hashtags", save_as="new", remember=False)]) is None  # a locked version's
    assert edit_choice([person, call(save_as="current"), person, call(save_as="new", remember=False)]) == "current"
    # The Assistant's own fixes, after a check or a new post in the same reply, don't count, whatever they say.
    assert edit_choice([person, made, tool(confirm={"decision": "approved"}), check, call(save_as="current")]) is None
    assert edit_choice([person, call(save_as="new"), check, call(save_as="current", remember=True)]) == "new"
    # A reply typed instead of Go ahead is the person speaking again.
    assert edit_choice([person, made, tool(confirm={"decision": "declined"}), call(save_as="new")]) == "new"


def test_the_snapshot_keeps_own_fixes_in_the_version_whatever_the_choice():
    from agent.context import edit_choice_block

    assert ('your own fixes after making, changing or checking a version go into that version itself '
            '(save_as "current")') in edit_choice_block("new")
    assert "don't need this: they go into that version itself" in edit_choice_block(None)


def test_the_assistant_is_told_how_paragraphs_are_counted_and_pointed_at():
    from agent.prompts import system_prompt

    text = " ".join(system_prompt().split())
    assert "[1] is the first line (the hook), and every block counts" in text
    assert "change only that part: edit_post with paragraph" in text
    assert '"> Post 63 · version 3 · paragraph 3"' in text and "the person pointed at that paragraph" in text
    assert "Write a fresh version (regenerate_version) only when the person asks for one" in text
    assert "Never add a version for your own fixes or to apply the notebook's rules" in text


def test_the_snapshot_says_whether_the_person_chose_yet(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    model = use_model(
        tool_response(("edit_post", {"post_id": post, "version_number": 1, "change_request": "Shorter",
                                     "save_as": "current"})),
        text_response("Done: version 1 is shorter."),
        text_response("You're welcome."),
    )
    chat = new_chat(agent_db)
    turn(chat, text="Make version 1 shorter, in the same version")
    first = text_of(model.calls[0]["messages"][-1])
    assert "# Changing posts in this chat\nNot chosen yet." in first
    turn(chat, text="Thanks")
    second = text_of(model.calls[2]["messages"][-1])
    assert 'The person chose to have changes made in the version itself (save_as "current")' in second


def test_a_fresh_version_waits_for_go_ahead(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    assert registry.needs_confirmation("regenerate_version")
    card = preview("regenerate_version", {"post_id": post, "version_number": 2})
    assert isinstance(card, ConfirmPreview) and card.title == "Write a fresh version of this post?"
    assert card.lines[1] == "Adds version 3, written again from the topic and its sources; versions 1 and 2 stay as they are"
    assert pipeline["write"] == []  # nothing is written until they press Go ahead
    missing = preview("regenerate_version", {"post_id": post, "version_number": 9})
    assert missing.is_error and missing.content[0]["text"] == f"Post {post} has no version 9."


@pytest.mark.parametrize(
    "count, words",
    [
        (1, "version 1 stays as it is"),
        (2, "versions 1 and 2 stay as they are"),
        (4, "versions 1 to 4 stay as they are"),
    ],
)
def test_the_fresh_version_card_names_the_versions_it_keeps(count, words):
    from agent.tools import posts

    assert posts.versions_kept(count) == words


def test_regenerate_writes_one_more_version(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    out, text, _ = act("regenerate_version", {"post_id": post, "version_number": 2})
    assert not out.is_error and "now has 3 versions" in text
    assert pipeline["write"][0]["count"] == 1 and len(pipeline["write"][0]["existing"]) == 2


def test_hashtags_change_the_version_itself(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    out, text, _ = act("set_hashtags", {"post_id": post, "version_number": 1, "hashtags": ["Copilot", "#ERP", "Sales"],
                                        "save_as": "current"})
    assert not out.is_error and text == f"Version 1 of post {post} now has these hashtags: #Copilot #ERP #Sales."
    assert out.cards[0]["action"] == "hashtags" and out.cards[0]["version_number"] == 1
    with agent_db() as s:
        assert s.query(PostVersion).count() == 2
        assert s.query(PostVersion).filter_by(post_id=post, version_number=1).one().hashtags == ["#Copilot", "#ERP", "#Sales"]


def test_new_hashtags_as_a_new_version_keep_the_caption(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    out, text, _ = act("set_hashtags", {"post_id": post, "version_number": 1, "hashtags": ["Copilot", "ERP"],
                                        "save_as": "new"})
    assert not out.is_error and out.summary == f"Made version 3 of post {post}"
    assert out.cards[0]["action"] == "changed" and out.cards[0]["version_number"] == 3
    with agent_db() as s:
        v1, v3 = (s.query(PostVersion).filter_by(post_id=post, version_number=n).one() for n in (1, 3))
        assert v3.hashtags == ["#Copilot", "#ERP"] and v3.caption == v1.caption and v1.hashtags != v3.hashtags


def test_a_chosen_version_keeps_its_hashtags(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    with agent_db() as s:
        s.query(PostVersion).filter_by(post_id=post, version_number=1).update({PostVersion.is_chosen: True})
    out, text, _ = act("set_hashtags", {"post_id": post, "version_number": 1, "hashtags": ["Copilot"],
                                        "save_as": "current"})
    assert out.is_error and text.startswith(
        f"Version 1 of post {post} can't be changed itself: This version is chosen. Save your hashtag changes as a new "
        "version instead. Tell the person and ask whether to save the change as a new version"
    )


@pytest.mark.parametrize("name, args", [
    ("edit_post", {"version_number": 1, "change_request": "Shorter", "save_as": "current"}),
    ("regenerate_version", {"version_number": 1}),
    ("set_hashtags", {"version_number": 1, "hashtags": ["Copilot"], "save_as": "current"}),
])
def test_a_post_in_review_is_not_changed(agent_db, pipeline, name, args):
    post = add_post(agent_db, add_topic(agent_db), status="Marketing approval")
    out, text, calls = act(name, {"post_id": post, **args})
    assert out.is_error and text.startswith(f"Post {post} is in Marketing approval: it can be changed only before")
    assert pipeline["edit"] == [] and pipeline["write"] == [] and calls == []


def test_an_unknown_post_says_how_to_find_it(agent_db, pipeline):
    out, text, _ = act("edit_post", {"post_id": 404, "version_number": 1, "change_request": "Shorter", "save_as": "new"})
    assert out.is_error and text == "There is no post 404. Use search_posts to find its id."


# ---------------------------------------------------------------------------
# checking a version


def test_check_post_lists_what_to_fix(agent_db):
    post = add_post(
        agent_db, add_topic(agent_db), versions=1, grounding_warning=True,
        unsupported_snippets=["Copilot cuts sales costs by 90%"], source_status="unreadable",
        hashtags=["#A", "#B", "#C", "#D", "#E", "#F", "#G", "#H"],
    )
    out, text, _ = act("check_post", {"post_id": post})
    assert not out.is_error and text.startswith(f"Post {post}, version 1:")
    # grouped by what can fix them: the caption and hashtags, the text on the image (the test's graphic is bare), the
    # sources, the image
    caption, on_image, sources, image = (
        text.index(h) for h in ("\n\nCaption and hashtags (", "\n\nText on the image (", "\n\nSources (", "\n\nImage:\n")
    )
    assert caption < on_image < sources < image
    assert caption < text.index("- 8 hashtags; use 3 to 5, all closely tied to the topic") < on_image
    assert on_image < text.index("- subheadline (the subtitle) is empty") < sources
    assert sources < text.index("- some lines were not found in the sources: Copilot cuts sales costs by 90%") < image
    assert "- the main source's page could not be read, so the post rests on the topic's summary" in text
    assert text.index("- no image yet (offer to make it once the text is right; generate_image does it)") > image
    assert text.endswith("compare the draft with them yourself.")
    assert out.summary.startswith("Found ") and out.summary.endswith(" to look at")
    # Own fixes go into the version itself, whatever the chat's choice (no new versions for them).
    assert "fix what you can in version 1 itself (save_as \"current\") without asking" in text
    assert "your own fixes never make a new version" in text and "fix only that paragraph" in text


def test_check_post_with_nothing_to_fix(agent_db, monkeypatch):
    post = add_post(agent_db, add_topic(agent_db), versions=1)
    monkeypatch.setattr("content_agent.post_check.findings", lambda **kw: post_check.Findings())
    out, text, _ = act("check_post", {"post_id": post})
    assert out.summary == "No problems found" and "the checks found nothing to fix" in text


def test_the_check_puts_what_an_edit_cannot_change_under_the_image_text():
    """An AI edit keeps the one-pager's image text, so its problems (and its unconfirmed lines) are kept apart from
    the caption's; the picture brief (visual_direction) is not checked: nobody sees or edits it."""
    found = post_check.findings(
        caption=CAPTION, hashtags=["#BusinessCentral", "#Copilot", "#ERP"],
        graphic={**GRAPHIC, "cta_line": "Let's talk."}, layout="one_pager",
        missing_info=[], topic_name="Copilot drafts sales emails", grounding_warning=False, unsupported_snippets=[],
        source_status="ok", has_image=True,
        citations=[
            {"part": cites.CAPTION, "label": "Caption 2", "text": "Sales teams answer faster.", "status": cites.UNCONFIRMED},
            {"part": cites.GRAPHIC, "label": "Headline", "text": "Copilot drafts your sales emails", "status": cites.UNCONFIRMED},
            {"part": cites.GRAPHIC, "label": "Section 1 body", "text": "Drafts from open quotes.", "status": cites.SOURCED},
        ],
    )
    assert found.sources == ["1 caption line(s) not confirmed by a source: “Sales teams answer faster.”"]
    assert "1 line(s) on the image not confirmed by a source: “Copilot drafts your sales emails”" in found.image_text
    assert any(p.startswith(post_check.FOOTER) for p in found.image_text)
    assert not any(p.startswith(post_check.FOOTER) for p in found.caption)
    assert found.no_image is False and post_check.NO_IMAGE not in found.lines()
    assert found.lines() == [*found.caption, *found.image_text, *found.sources]


def test_check_post_picks_the_chosen_version_and_names_the_ones_there_are(agent_db):
    post = add_post(agent_db, add_topic(agent_db), versions=3)
    with agent_db() as s:
        s.query(PostVersion).filter_by(post_id=post, version_number=2).update({PostVersion.is_chosen: True})
    _, text, _ = act("check_post", {"post_id": post})
    assert text.startswith(f"Post {post}, version 2")
    out, text, _ = act("check_post", {"post_id": post, "version_number": 9})
    assert out.is_error and text == f"Post {post} has no version 9 (it has 1, 2, 3)."


# ---------------------------------------------------------------------------
# submitting for review


def test_submit_asks_first_then_requests_and_submits_and_tells_marketing(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    card = preview("submit_for_review", {"post_id": post, "version_number": 2})
    assert isinstance(card, ConfirmPreview) and card.title == "Send this version for review?"
    assert card.lines[0] == f"Post {post} · “Copilot drafts sales emails in Business Central”"
    assert card.warnings[0] == "No image yet: reviewers will see the text only. You can ask for it here first."
    assert not any("The check found: no image yet" in w for w in card.warnings)

    out, text, _ = act("submit_for_review", {"post_id": post, "version_number": 2})
    assert not out.is_error and "It is now in Marketing approval" in text
    assert out.cards[0]["action"] == "submitted" and out.cards[0]["status"] == "Marketing approval"
    with agent_db() as s:
        v2 = s.query(PostVersion).filter_by(post_id=post, version_number=2).one()
        assert v2.is_chosen is True
        req = s.query(ApprovalRequest).one()
        assert (req.version_number, req.stage, req.status, req.requested_by_id) == (2, "marketing", "pending", JOY.id)
        assert sorted(n.user_id for n in s.query(Notification).all()) == [ADA.id, MIA.id]
        rows = s.query(AuditLog).filter(AuditLog.action.in_(["choose_version", "submit_for_review"])).all()
        assert sorted(r.action for r in rows) == ["choose_version", "submit_for_review"]
        assert all(r.details["via"] == "assistant" and r.user_id == JOY.id for r in rows)

    again = preview("submit_for_review", {"post_id": post, "version_number": 2})
    assert again.is_error and again.content[0]["text"] == f"Version 2 of post {post} is already in Marketing approval."


def test_an_admin_can_approve_their_own_post_at_both_stages(agent_db, pipeline):
    from app.auth import CurrentUser

    post = add_post(agent_db, add_topic(agent_db))
    ada = CurrentUser(ADA.id, ADA.email, ADA.name, "admin")
    with agent_db() as s:
        s.get(Post, post).owner_id = ADA.id
    pick = {"platform": "LinkedIn", "version_number": 2}
    content.choose_version(post, content.ChooseVersionRequest(**pick), ada)
    content.submit_for_review(post, content.SubmitForReviewRequest(**pick), ada)
    for stage in ("marketing", "director"):
        row = content.list_approval_requests(status="pending", stage=stage, current_user=ada)[0]
        content.approve_request(row["id"], ada)
    with agent_db() as s:
        assert [(r.stage, r.status, r.requested_by_id, r.reviewed_by_id) for r in
                s.query(ApprovalRequest).order_by(ApprovalRequest.id)] == [
            ("marketing", "approved", ADA.id, ADA.id), ("director", "approved", ADA.id, ADA.id)]
        assert s.query(PostVersion).filter_by(post_id=post, version_number=2).one().is_approved is True
        assert s.query(Notification).filter_by(user_id=ADA.id).count() == 0  # not told of their own approvals


def test_submit_of_a_version_that_does_not_exist(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    out = preview("submit_for_review", {"post_id": post, "version_number": 5})
    assert out.is_error and "has no version 5" in out.content[0]["text"]


# ---------------------------------------------------------------------------
# the Activity log


def test_the_activity_log_says_what_the_assistant_did(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    act("edit_post", {"post_id": post, "version_number": 1, "change_request": "Shorter", "save_as": "new"})
    with agent_db() as s:
        s.add(AuditLog(user_id=JOY.id, action="content_edit_ai", entity_type="post", entity_id=str(post), details={}))
        s.add(AuditLog(user_id=JOY.id, action="assistant_note_added", entity_type="assistant_note", entity_id="1",
                       details={"kind": "rule", "title": "Short captions", "by": "assistant"}))
        s.add(AuditLog(user_id=JOY.id, action="assistant_note_added", entity_type="assistant_note", entity_id="2",
                       details={"kind": "rule", "title": "No competitors", "by": "person"}))
    with agent_db() as s:
        everything = activity.page(s, activity.Filters())["items"]
        by_assistant = activity.page(s, activity.Filters(kind="assistant"))["items"]
    edits = [i["summary"] for i in everything if i["summary"].startswith("Edited a post with AI")]
    assert sorted(edits) == ["Edited a post with AI", "Edited a post with AI (by the Assistant)"]
    assert len(by_assistant) == 2
    assert {i["summary"] for i in by_assistant} == {
        "Edited a post with AI (by the Assistant)",
        "Added a note to the Assistant's notebook (done by the Assistant in their chat)",
    }


def test_rows_written_outside_a_tool_are_not_stamped(agent_db, pipeline):
    post = add_post(agent_db, add_topic(agent_db))
    ctx = ctx_for()
    execute_tool(ctx, {"id": "t1", "name": "edit_post",
                       "input": {"post_id": post, "version_number": 1, "change_request": "Shorter", "save_as": "new"}})
    with agent_db() as s:
        assert "via" not in (s.query(AuditLog).filter_by(action="content_edit_ai").one().details or {})


# ---------------------------------------------------------------------------
# the pipeline's token usage


def test_usage_is_recorded_only_while_someone_listens():
    usage_log.record(response("gpt-x", 10, 5), "content")  # no one listening: nothing happens
    with usage_log.collect() as calls:
        usage_log.record(response("gpt-x", 10, 5, 3), "content")
        usage_log.record(SimpleNamespace(model="gpt-x"), "content")  # no usage on the response
        usage_log.record(SimpleNamespace(model="gpt-x", usage=SimpleNamespace(input_tokens="bad")), "edit")
    assert calls == [{"purpose": "content", "model": "gpt-x", "input_tokens": 10, "output_tokens": 5,
                      "cached_tokens": 3}]


def test_the_writer_and_the_editor_report_their_usage():
    """The real ContentLLM and EditLLM (their openai client faked) report each response's usage."""
    from test_content_citations import CONFIG, GOOD, SOURCES, TOPIC, _content, _pages

    llm, fake = _content([GOOD])
    real_create = fake.create
    fake.create = lambda **kw: SimpleNamespace(**vars(real_create(**kw)), **vars(response("gpt-5.4", 3000, 900, 1000)))
    with usage_log.collect() as calls:
        llm.generate_versions(**TOPIC, sources=SOURCES, source_fetcher=_pages)
    assert calls == [{"purpose": "content", "model": "gpt-5.4", "input_tokens": 3000, "output_tokens": 900,
                      "cached_tokens": 1000}]

    from content_agent.edit_client import EditLLM

    answer = {"caption": "Shorter caption.", "hashtags": ["PowerPages"], "image_text": "x", "post_description": "d",
              "citations": []}
    edit = EditLLM(CONFIG)
    edit_fake = type(fake)([answer])
    create = edit_fake.create
    edit_fake.create = lambda **kw: SimpleNamespace(**vars(create(**kw)), **vars(response("gpt-5-mini", 800, 200)))
    edit._client = SimpleNamespace(responses=edit_fake)
    with usage_log.collect() as calls:
        edit.apply_edit(topic_name=TOPIC["topic_name"], caption=TOPIC["caption"], short_brief=TOPIC["short_brief"],
                        current_caption="Old caption.", current_hashtags=["PowerPages"], current_image_text="x",
                        change_request="Shorter", source_link=None, sources=SOURCES, source_fetcher=_pages)
    assert [(c["purpose"], c["model"], c["input_tokens"]) for c in calls] == [("edit", "gpt-5-mini", 800)]
