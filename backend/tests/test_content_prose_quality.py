"""Unit tests for the stitched-fragment defect found and fixed after reviewing
two real generated posts (post 27/28 in this session's live test): the model
was satisfying the "cite a verbatim snippet" grounding rule by pasting the
snippet itself as the visible headline/title text, producing two source
fragments stitched together with no connecting grammar. Covers both the
code-side `_one_statement` check (content_agent.llm_client.check_graphic)
and the `source_type`-driven CTA rule in build_instructions - pure logic, no
API calls, no DB."""
from __future__ import annotations

from research_agent.config import AzureOpenAIConfig
from content_agent.llm_client import ContentLLM, _one_statement, check_graphic

_REAL_BROKEN_HEADLINE = (
    "Tenant private links often block storage events — allow approved Blob events? "
    "Balance event-driven"
)
_REAL_GOOD_HEADLINE = "CPQ Built Within Dynamics 365 Sales"


def test_one_statement_flags_the_real_broken_headline_from_post_27():
    assert _one_statement(_REAL_BROKEN_HEADLINE, "headline") != []


def test_one_statement_allows_a_real_clean_headline():
    assert _one_statement(_REAL_GOOD_HEADLINE, "headline") == []


def test_one_statement_allows_empty_text():
    assert _one_statement("", "headline") == []


def _headline_boxes_graphic(headline: str) -> dict:
    return {
        "headline": headline,
        "boxes": [
            {"title": "Problem", "detail": ""},
            {"title": "Mechanism", "detail": ""},
            {"title": "Outcome", "detail": ""},
        ],
        "bottom_line": "Modernizing starts with knowing which customizations still add value.",
    }


def test_check_graphic_flags_the_real_broken_headline():
    problems = check_graphic(_headline_boxes_graphic(_REAL_BROKEN_HEADLINE), "headline_boxes")
    assert any("headline reads as more than one sentence" in p for p in problems)


def test_check_graphic_accepts_a_clean_headline():
    problems = check_graphic(_headline_boxes_graphic(_REAL_GOOD_HEADLINE), "headline_boxes")
    assert not any("reads as more than one sentence" in p for p in problems)


def test_check_graphic_flags_a_box_title_stitched_from_two_sentences():
    g = _headline_boxes_graphic(_REAL_GOOD_HEADLINE)
    g["boxes"][0]["title"] = "It works. It scales."
    problems = check_graphic(g, "headline_boxes")
    assert any("box 1 title reads as more than one sentence" in p for p in problems)


def test_check_graphic_flags_a_carousel_slide_title_stitched_from_two_sentences():
    g = {
        "headline": "One ERP. Many Plants.",
        "slides": [
            {"title": "It breaks. It scales badly.", "body": "A body with enough words to pass the word count check easily."},
            {"title": "Keep the core the same", "body": "Another body with enough words to pass the word count check easily."},
            {"title": "Let sites flex where needed", "body": "Another body with enough words to pass the word count check easily."},
            {"title": "Ask if it is required", "body": "Another body with enough words to pass the word count check easily."},
        ],
        "cta_line": "Join the case study session at Convergence 2026.",
    }
    problems = check_graphic(g, "carousel")
    assert any("slide 1 title reads as more than one sentence" in p for p in problems)


def test_the_prompt_never_asks_to_point_at_a_video_above():
    """Marketing's guidelines (21 Dec 2026): one-pagers are written from blogs, and "watch the clip above" is a phrase
    we keep out, so no source gets a "watch the walkthrough above" close."""
    config = AzureOpenAIConfig(endpoint="https://example.test", api_key="x", deployment="x", fallback_deployment=None, reasoning_effort=None)
    llm = ContentLLM(config)
    instructions = llm.build_instructions(
        industry="IT", platform="LinkedIn", topic_name="Example Topic",
        caption="Example caption.", short_brief="Example brief.",
        sources=[],
        tone_rules=None, voice_guide=None, version_count=1,
    )
    assert "watch the full walkthrough" not in instructions


# ---- Marketing's review of the improved one-pagers (21 Dec 2026) ---------------------------------------------------
from content_agent import llm_client as lc  # noqa: E402


def test_developer_terms_are_sent_back_unless_the_product_or_topic_is_named_with_them():
    # From the Improved sheet: "Spark notebooks", "Delta tables", "credential vending", "azd".
    text = "Run Spark notebooks on Delta tables with credential vending, then deploy with azd and the CLI."
    assert lc.jargon_in(text) == ["notebooks", "Delta tables", "credential vending", "azd", "CLI", "Spark"]
    [problem] = lc.plain_language_problems(text, "caption")
    assert problem.startswith("caption uses developer terms (notebooks, Delta tables") and "business readers" in problem
    assert lc.jargon_in("Ship agents through your CI/CD pipeline from one repo.", "CI/CD for Copilot Studio agents") == [
        "repo"]
    assert lc.jargon_in("A notebook and two notebooks", "Fabric notebooks") == []  # singular and plural are one word
    assert lc.jargon_in("New ideas spark faster decisions across the business.") == []  # Spark only as a name
    assert lc.plain_language_problems("Teams test a change before it goes live.", "caption") == []


def test_other_platforms_are_found_as_whole_names_and_azure_databricks_is_microsofts():
    found = lc.wording_problems("Federate catalogs from AWS Glue and Google Cloud Storage into OneLake.", "caption")
    assert found == ["caption names another company's platform (AWS, Google); keep competitor names out and describe "
                     'it generically (for example "other clouds", "your existing data warehouse")']
    assert lc.wording_problems("Azure Databricks and GitHub work with Fabric.", "caption") == []
    assert lc.wording_problems("Some sage advice: let the sap rise and slack off less.", "caption") == []  # lowercase
    assert lc.wording_problems("Move from SAP or Salesforce to Dynamics 365.", "the graphic text") == [
        "the graphic text names another company's platform (Salesforce, SAP); keep competitor names out and describe "
        'it generically (for example "other clouds", "your existing data warehouse")']


def test_a_label_hook_or_one_that_repeats_the_title_is_sent_back():
    title = "Server-Side Telemetry for Power Pages"
    assert any("reads like a label" in p for p in lc.hook_problems("Server-side telemetry for Power Pages (Preview)\n\nx",
                                                                   title))
    assert any("reads like a label" in p for p in lc.hook_problems("Now generally available: faster sites\n\nx", title))
    assert any("repeats the Title" in p for p in lc.hook_problems("Server-side telemetry for Power Pages sites\n\nx",
                                                                  title))
    assert lc.hook_problems("Your portal is slow. Do you know why?\n\nx", title) == []
    assert lc.hook_problems("Smarter agents. Smarter business.\n\nx", title) == []
    assert lc.hook_problems("Join us at Convergence (Booth 12)\n\nx", title, "event_or_webinar") == []


def test_each_post_turns_its_hook_angle_caption_close_and_footer_and_one_version_gets_them_too():
    one = lc._angles_block(1, 0, lc.rotation_seed("Phishing detection agent for Power Pages"), "one_pager")
    other = lc._angles_block(1, 0, lc.rotation_seed("Mirroring in Microsoft Fabric"), "one_pager")
    assert one.startswith("\nVERSION\n- hook angle - ") and "- caption close - " in one and "- footer (cta_line) - " in one
    assert one != other
    assert lc.rotation_seed("  Mirroring in  Microsoft Fabric ") == lc.rotation_seed("mirroring in microsoft fabric")
    three = lc._angles_block(3, 0, 7, "one_pager")
    assert three.count("  - Version ") == 3
    assert "caption close" not in lc._angles_block(2, 0, 7, "carousel")  # closes and footers are the one-pager's
    # A version's caption close and footer are never both "Let's talk", and only 1 style in 5 uses it.
    lets_talk = [i for i, c in enumerate(lc._CLOSES) if "Let's talk" in c]
    footers_lets_talk = [i for i, f in enumerate(lc._FOOTERS) if "Let's talk" in f]
    assert len(lets_talk) == len(footers_lets_talk) == 1
    for k in range(len(lc._CLOSES)):
        both = "Let's talk" in lc._CLOSES[k] and "Let's talk" in lc._FOOTERS[(k + lc._FOOTER_OFFSET) % len(lc._FOOTERS)]
        assert not both


def test_lets_talk_is_used_once_a_version_and_once_a_post():
    both = lc.closing_problems("Hook.\n\nBody.\n\nPlanning your portal rollout? Let\u2019s talk.",
                               {"cta_line": "Planning a portal rollout? Let's talk."})
    assert both == ['the caption and the footer (cta_line) both say "Let\'s talk"; close each in the style given for '
                    "this version"]
    assert lc.closing_problems("Hook.\n\nBody.\n\nPlanning your portal rollout? Let's talk.",
                               {"cta_line": "Want safer portals for your customers? Talk to our experts."}) == []
    two = lc.check_version_set(["One.\n\nLet's talk.", "Two.\n\nLet's talk."],
                               [{"headline": "A", "cta_line": "x"}, {"headline": "B", "cta_line": "y"}])
    assert two == ['more than one caption ends with "Let\'s talk"; close each version in its own style']
    footers = lc.check_version_set(["One?", "Two?"], [{"headline": "A", "cta_line": "Plans? Let's talk."},
                                                      {"headline": "B", "cta_line": "Ideas? Let's talk."}])
    assert any("more than one footer" in p for p in footers)


# ---- the review of the After-review sheet (21 Dec 2026) -------------------------------------------------------------
def test_a_close_or_footer_that_is_only_a_fixed_ending_is_sent_back():
    # 4 of 10 After-review captions ended on the bare line "Connect with us to get started."
    bare = lc.closing_problems("Hook.\n\nBody.\n\nConnect with us to get started.", {"cta_line": "Talk to our experts."})
    assert bare == ['the caption\'s close is only "Connect with us to get started."; tie it to this topic in a few words '
                    "of your own, then end with it",
                    'the footer (cta_line) is only "Talk to our experts."; tie it to this topic in a few words of your '
                    "own, then end with it"]
    tied = lc.closing_problems("Hook.\n\nBody.\n\nTesting AI scheduling this quarter? Connect with us to get started.",
                               {"cta_line": "Want faster dispatch for your field teams? Talk to our experts."})
    assert tied == []


def test_a_line_copied_from_the_prompts_examples_is_sent_back_but_a_shape_with_its_own_words_is_not():
    caption = "Smarter agents. Smarter business.\n\nBody.\n\nNeed it running in your business? Reach out to DynaTech " \
              "Systems and we'll help set it up."
    found = lc.copied_example_problems(caption, {"cta_line": "Need help setting up AI scheduling? We're here to help."})
    assert [p.split(" copies")[0] for p in found] == ["the hook (first line)", "the caption's close",
                                                      "the footer (cta_line)"]
    # The same opening sentence with a new ending is still the example's line.
    assert lc.copied_example("Smarter agents. Smoother launches.") == "Smarter agents. Smarter business."
    # A shape followed with the topic's own words is what the shapes are for.
    assert lc.copied_example("Need help setting up Link to Fabric monitoring? We're here to help.") == ""
    assert lc.copied_example("Want safer Power Pages sites? Talk to our experts.") == ""
    assert lc.copied_example("Smarter data. Faster decisions.") == ""
    assert lc.copied_example("Connect with us to get started.") == ""  # a fixed ending alone is checked as a bare close
    assert "Smarter agents. Smarter business." in lc._EXAMPLE_LINES
    assert "Want proactive protection for your Power Pages sites? Talk to our experts." in lc._EXAMPLE_LINES


def test_the_topics_id_turns_the_styles_so_a_runs_posts_spread_evenly():
    config = AzureOpenAIConfig(endpoint="https://example.test", api_key="x", deployment="x", fallback_deployment=None,
                               reasoning_effort=None)
    llm = ContentLLM(config)

    def styles(rotation):
        text = llm.build_instructions(industry="IT", platform="LinkedIn", topic_name="Same topic", caption="c.",
                                      short_brief="b.", sources=[], tone_rules=None, voice_guide=None,
                                      version_count=1, layout="one_pager", rotation=rotation)
        return text[text.index("\nVERSION\n"):].split("\n\n")[0]

    closes = [next(c for c in lc._CLOSES if f"- caption close - {c}" in styles(topic_id)) for topic_id in range(258, 268)]
    assert all(closes.count(c) == 2 for c in lc._CLOSES)  # 10 consecutive topics: each close twice
    assert styles(258) == styles(258) and styles(258) != styles(259)
    without = llm.build_instructions(industry="IT", platform="LinkedIn", topic_name="Same topic", caption="c.",
                                     short_brief="b.", sources=[], tone_rules=None, voice_guide=None, version_count=1,
                                     layout="one_pager")
    assert f"- hook angle - {lc._ANGLES[lc.rotation_seed('Same topic') % len(lc._ANGLES)]}" in without


def test_the_app_turns_the_styles_by_the_topics_id():
    import inspect

    from app.routers import content as content_router

    assert "rotation=topic_id" in inspect.getsource(content_router._run_content_llm)


def test_a_hook_that_keeps_an_examples_frame_is_sent_back_but_a_short_shape_may_be_followed():
    # The After-review rerun (21 Dec 2026): two posts opened on Marketing's example with a few words swapped.
    example = "The most expensive repair is the one you didn't see coming."
    for hook in ("The most costly outage is the one you didn't predict.",
                 "The most costly stale data is the one you don\u2019t see."):
        assert lc.echoed_example(hook) == example
        [problem] = lc.copied_example_problems(f"{hook}\n\nBody.", {"cta_line": ""})
        assert problem.startswith(f'the hook (first line) keeps the example "{example}" with a few words swapped')
    assert lc.echoed_example("Your portal still runs. But what is it costing you?") == \
        "Your legacy ERP still runs. But what is it costing you?"
    for own in ("Clear models. Clear answers.", "Reports look stale. Where can your team see sync problems?",
                "The hardest choice shouldn't be between your warehouse and your reports.",
                "Uptime is slipping \u2014 can AI scheduling help?"):
        assert lc.echoed_example(own) == "", own
    # An exact copy is reported once, as a copy.
    assert len(lc.copied_example_problems(f"{example}\n\nBody.", {"cta_line": ""})) == 1


def test_developer_setup_from_the_24_dec_pages_is_sent_back():
    # Real lines from the Catalog Federation, prompt agents and Foundry plugin pages.
    for line, words in [
        ("Commit config: Commit azure.yaml, .gitignore, and any project folders used.", ["azure.yaml", ".gitignore"]),
        ("Exclude env state: Leave the .azure environment folder out of Git.", ["Git", ".azure"]),
        ("Set up an app and service principal with an OIDC federated credential for main.",
         ["service principal", "OIDC", "federated credential"]),
        ("Open the Foundry canvas: Use /open-foundry-canvas, sign in, and select your project.",
         ["/open-foundry-canvas"]),
        ("Protocol-first: Built on the open Apache Iceberg REST catalog protocol.", ["Protocol", "REST"]),
        ("Continuous sync: Keeps OneLake's metadata view aligned.", ["metadata"]),
    ]:
        assert lc.jargon_in(line) == words, line
    # Everyday words that look alike.
    for line in ("Secure sign-in/out for the rest of your team, on .NET sites and/or GitHub.",
                 "Follow safety protocols in every plant.", "Connect agents with the Model Context Protocol.",
                 "Refine configurations in Microsoft's secure environment.", "Track 24/7 and client/server activity."):
        assert lc.jargon_in(line) == [], line


def test_costs_and_caveats_are_not_listed_as_benefits():
    def second(heading, *items):
        return [{"title": "Key Capabilities", "bullets": []}, {"title": heading, "bullets": list(items)}]

    caveats = ("Cost Consideration: Application Insights ingestion and retention can incur Azure charges.",
               "Client Telemetry Note: Browser page views require separate browser telemetry.",
               "Wider reach: Mobile use needs an additional license.", "Reports: Export is not yet supported.")
    for heading in ("What Makes It Valuable?", "What Makes It Different?", "Key Benefits"):
        problems = lc.placement_problems(second(heading, *caveats))
        assert len(problems) == 4 and all("a cost or a caveat" in p for p in problems), heading
    assert lc.placement_problems(second("How to Get Started", *caveats)) == []  # tips may warn about a cost
    good = ("Lower spend: Teams avoid additional storage charges.", "No extra costs: It comes with your plan.",
            "Fewer prerequisites: Setup takes minutes.", "Clear budgets: Leaders see spending in one place.")
    assert lc.placement_problems(second("Key Benefits", *good)) == []


def test_the_introduction_is_one_paragraph():
    g = lc.tidy_graphic({"intro": "Business users expect a correct answer.\nPrepare the model\r\n\r\n first."}, "one_pager")
    assert g["intro"] == "Business users expect a correct answer. Prepare the model first."


def test_the_28_dec_retest_lines_costs_as_advice_and_outcomes_that_start_with_a_verb():
    def page(first, one, second, two):
        return [{"title": first, "bullets": one}, {"title": second, "bullets": two}]

    costs = page("Key Capabilities", ["Test Cost Awareness: CI runs consume tokens, which can incur usage costs."],
                 "Why It Matters", ["Predictable Testing Costs: Plan for token and tool usage as tests run.",
                                    "Predictable costs: One price covers every team."])
    assert [p.split(" names")[0] for p in lc.placement_problems(costs)] == ["section 1 item 1", "section 2 item 1"]
    fine = page("Key Capabilities", ["Usage reports: Teams see spending in one place."], "What It Means for Your Business",
                ["Lower storage cost risk: Keep a single copy of your data where it already lives.",
                 "Cleaner alerts: Select which categories to export to reduce noise."])
    assert lc.placement_problems(fine) == []
    # A step is still a step, and what the product costs today is still a fair challenge.
    assert len(lc.placement_problems(page("Key Capabilities", [], "Key Benefits", ["Git reviews: Keep it in one place.",
                                                                                "Keep Working: Explore more."]))) == 2
    assert lc.placement_problems(page("The Challenges It Solves", ["Higher costs: Every copy needs extra storage fees.",
                                                                   "Lower productivity: Teams wait for reports."],
                                      "Key Benefits", [])) == []
