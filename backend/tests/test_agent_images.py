"""The Assistant making a version's image (agent/tools/posts.py generate_image, 28 Dec 2026): at once when the person
asks for one, a "Go ahead?" card when it would replace an image or nobody asked, never for a version in review; its
steps and its token usage. The image models are fakes: no network."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from agent.llm.fake import text_response, tool_response
from agent.tools.posts import IMAGE_ASKED_RE, IMAGE_NOT_ASKED_RE
from agent.tools.registry import ConfirmPreview
from app.db.models import AgentTraceEvent, AuditLog, PostVersion
from app.routers import content
from content_agent import usage as usage_log
from visual_agent.image_prompt_client import ImagePromptLLM
from visual_agent.visual_client import VisualAgent, VisualAgentError
from agent_fakes import JOY, agent_db, messages, new_chat, of_type, turn, use_model  # noqa: F401
from test_agent_posts import act, add_post, add_topic, preview
from test_post_design import image_models  # noqa: F401

ASK = "Generate the image for post {post} version 1."


def set_version(get_session, post: int, number: int = 1, **values) -> None:
    with get_session() as s:
        s.query(PostVersion).filter_by(post_id=post, version_number=number).update(values)


def image_of(get_session, post: int, number: int = 1) -> str | None:
    with get_session() as s:
        return s.query(PostVersion.image_link).filter_by(post_id=post, version_number=number).scalar()


def test_asking_for_an_image_makes_it_at_once_with_its_steps(agent_db, image_models):
    post = add_post(agent_db, add_topic(agent_db))
    use_model(tool_response(("generate_image", {"post_id": post, "version_number": 1})), text_response("It's in the panel."))
    chat = new_chat(agent_db, JOY)
    events = turn(chat, JOY, text=ASK.format(post=post))
    assert of_type(events, "confirm") == [] and events[-1]["status"] == "done"
    call = of_type(events, "tool_call")[0]
    assert (call["name"], call["post_id"], call["version_number"]) == ("generate_image", post, 1)
    assert call["label"] == f"Making the image of version 1 (post {post})"
    steps = ["Laying out the page", "Deciding what the picture shows", "Making the picture",
             "Putting the text and the logo on the page"]
    assert [e["text"] for e in of_type(events, "progress")] == steps
    card = of_type(events, "card")[0]["card"]
    assert (card["action"], card["post_id"], card["version_number"], card["versions"]) == ("image", post, 1, 2)
    assert image_of(agent_db, post) and image_of(agent_db, post, 2) is None
    saved = next(m for m in messages(agent_db, chat) if m.role == "tool").meta
    done = next(iter(saved["tools"].values()))
    assert done["summary"] == "Made the image of version 1" and [s["text"] for s in done["steps"]] == steps
    with agent_db() as s:
        row = s.query(AuditLog).filter_by(action="generate_image").one()
        assert row.user_id == JOY.id and row.details["via"] == "assistant"


def test_replacing_an_image_asks_first(agent_db, image_models):
    post = add_post(agent_db, add_topic(agent_db), versions=1)
    set_version(agent_db, post, image_link="old.png")
    use_model(tool_response(("generate_image", {"post_id": post, "version_number": 1})), text_response("Done."))
    chat = new_chat(agent_db, JOY)
    events = turn(chat, JOY, text=ASK.format(post=post))
    card = of_type(events, "confirm")[0]["confirm"]
    assert card["title"] == "Make a new image for this version?"
    assert card["warnings"] == ["It replaces the image version 1 has now, with any changes made to it in the image editor."]
    assert image_of(agent_db, post) == "old.png"
    events = turn(chat, JOY, approved=True)
    assert of_type(events, "card")[0]["card"]["action"] == "image" and image_of(agent_db, post) != "old.png"


def test_an_image_nobody_asked_for_asks_first(agent_db, image_models):
    post = add_post(agent_db, add_topic(agent_db), versions=1)
    use_model(tool_response(("generate_image", {"post_id": post, "version_number": 1})), text_response("OK."))
    events = turn(new_chat(agent_db, JOY), JOY, text=f"Check post {post}")
    assert of_type(events, "confirm")[0]["confirm"]["title"] == "Make the image for this version?"
    assert image_of(agent_db, post) is None


@pytest.mark.parametrize("text, asked", [
    ("Generate the image for post 79 version 1.", True), ("make image", True), ("Can you create a picture for it?", True),
    ("Make a post from topic 5 with an image", True), ("I want an image for this post", True),
    ("Make a post from topic 5", False), ("Make a post but no image", False), ("Don't make an image yet", False),
    ("Make it shorter. The image is fine.", False),
])
def test_which_messages_ask_for_an_image(text, asked):
    assert (bool(IMAGE_ASKED_RE.search(text)) and not IMAGE_NOT_ASKED_RE.search(text)) is asked


def test_a_quoted_paragraph_does_not_ask_for_an_image(agent_db, image_models):
    post = add_post(agent_db, add_topic(agent_db), versions=1)
    use_model(tool_response(("generate_image", {"post_id": post, "version_number": 1})), text_response("OK."))
    text = f"> Post {post} · version 1 · paragraph 2\n> Copilot can create an image too.\n\nMake this shorter"
    assert of_type(turn(new_chat(agent_db, JOY), JOY, text=text), "confirm")


@pytest.mark.parametrize("status", ["Marketing approval", "Director approval", "Posted"])
def test_a_version_in_review_or_later_keeps_its_image(agent_db, image_models, monkeypatch, status):
    post = add_post(agent_db, add_topic(agent_db), versions=1)
    real = content.get_post

    def in_review(post_id):
        view = real(post_id)
        view["platforms"][0]["versions"][0]["status"] = status
        return view

    monkeypatch.setattr(content, "get_post", in_review)
    args = {"post_id": post, "version_number": 1}
    for out in (preview("generate_image", args), act("generate_image", args)[0]):
        assert out.is_error and out.content[0]["text"].startswith(f"Version 1 of post {post} is in {status}: ")
    assert image_of(agent_db, post) is None


def test_unknown_posts_and_versions_and_a_failing_model(agent_db, image_models, monkeypatch):
    post = add_post(agent_db, add_topic(agent_db), versions=1)
    assert preview("generate_image", {"post_id": 404, "version_number": 1}).is_error
    out = preview("generate_image", {"post_id": post, "version_number": 9})
    assert out.is_error and out.content[0]["text"].startswith(f"Post {post} has no version 9.")

    class Broken:
        def __init__(self, config):
            pass

        def generate_image(self, brief, size=None):
            raise VisualAgentError("image generation failed: busy.")

    monkeypatch.setattr(content, "VisualAgent", Broken)
    out, text, _ = act("generate_image", {"post_id": post, "version_number": 1})
    assert out.is_error and out.cards == [] and image_of(agent_db, post) is None
    assert text == ("The image could not be made: image generation failed: busy. Tell the person, and try again only if "
                    "they ask.")
    assert isinstance(preview("generate_image", {"post_id": post, "version_number": 1}), ConfirmPreview)


def test_the_image_models_calls_are_counted():
    """Both calls of an image note their tokens, the image model's under its own name (its answer doesn't give one)."""
    used = SimpleNamespace(input_tokens=90, output_tokens=6000, input_tokens_details=None)
    painter = VisualAgent.__new__(VisualAgent)
    painter._config = SimpleNamespace(image_deployment="gpt-image", image_size="1024x1024")
    answer = SimpleNamespace(data=[SimpleNamespace(b64_json="aW1n")], usage=used)
    painter._client = SimpleNamespace(images=SimpleNamespace(generate=lambda **kw: answer))
    writer = ImagePromptLLM.__new__(ImagePromptLLM)
    writer._config = SimpleNamespace(deployment="gpt-brief")
    call = SimpleNamespace(type="function_call", name="submit_image_brief", arguments='{"image_brief": "A desk."}')
    reply = SimpleNamespace(model="gpt-brief-1", usage=used, output=[call])
    writer._client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kw: reply))
    with usage_log.collect() as calls:
        assert writer._request_brief("i") == "A desk." and painter.generate_image("A desk.") == b"img"
    assert [(c["purpose"], c["model"], c["output_tokens"]) for c in calls] == [
        ("image_brief", "gpt-brief-1", 6000), ("image", "gpt-image", 6000),
    ]


def test_the_assistant_is_told_when_to_make_an_image():
    from agent.prompts import system_prompt

    text = " ".join(system_prompt().split())
    assert "When the person asks for an image, call generate_image straight away" in text
    assert "Never make one they didn't ask for" in text and "make images" not in text
