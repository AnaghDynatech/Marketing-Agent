"""Format cards and marketing-written examples for the Content Agent.

Everything here was derived from the 207 marketing files (Content.zip). Each
card is a short set of rules for ONE kind of graphic; the Content Agent gets
only the card for the format being produced, plus two marketing-written
examples of that format (picked at random each run so versions don't all copy
the same example).

The examples are a FORMAT REFERENCE ONLY: the prompt tells the model that the
facts inside them must never be used.
"""
from __future__ import annotations

import json
import random
from typing import Any

# --------------------------------------------------------------------------
# Panel roles the model may use (also the enum in the output schema).
# --------------------------------------------------------------------------
PANEL_ROLES = [
    "cover",           # carousel cover slide
    "content",         # a normal carousel slide or a free-titled one-pager section
    "cta",             # closing carousel slide
    "overview",        # one-pager opening section
    "capabilities",    # one-pager list of capabilities
    "why_it_matters",  # one-pager closing section
    "benefits",        # one-pager list of benefits
    "point",           # single-image: one of exactly three points
    "bottom_line",     # single-image: the one-sentence takeaway
    "eyebrow",         # event/webinar: small label above the headline
    "details",         # event/webinar: date | time | place | booth
    "card",            # event/webinar: a titled box with 3-4 short items
    "speakers",        # event/webinar: speaker strip
]

FORMAT_ORDER = ["carousel", "one_pager", "single_image", "webinar_promo", "event_poster"]

# --------------------------------------------------------------------------
# Format cards
# --------------------------------------------------------------------------
FORMATS: dict[str, dict[str, Any]] = {
    "carousel": {
        "label": "LinkedIn carousel",
        "card": """\
FORMAT CARD - carousel (the most used house format: about three in four product-update and insight posts)
- 6 to 8 panels in total: one `cover`, 4 to 6 `content`, one `cta` (6 is the newest house style).
- `cover`: title is the headline, 3 to 10 words. body is one subheadline sentence, at most 20 words.
- each `content` panel: ONE idea. title is a statement of that idea, at most 10 words (typical: 7). body is 15 to 35 words, never more than 50. For a list of features use `items` (3 to 4 items, `lead` 2 to 5 words + `text` at most 14 words) and keep body to one sentence or leave it empty.
- Order for a product update: what changed, then one feature or step per panel, then a recap panel ("why it matters"), then `cta`.
- Order for an insight: the problem or claim, then 3 to 5 points (signs, ways, myths, what to standardise), then the reframe, then `cta`.
- `cta` panel: title is a question or invitation tied to this topic. body is ONE sentence on how DynaTech Systems helps with this exact topic. Do not write an email, website or phone number - the code adds the contact block.
- Every panel needs a different title. Do not repeat a sentence from the caption on a panel.
- headline = the cover title; subheadline = the cover body (repeat them in the `creative` fields).""",
        "required_facts": [],
        "examples": [
            {
                "note": "Insight carousel, newest house style (6 slides, one headline and one body per slide)",
                "creative": {
                    "headline": "One ERP. Many Plants.",
                    "subheadline": "Whose way of working wins? Here's how manufacturers build a global template that sticks.",
                    "panels": [
                        {"role": "cover", "title": "One ERP. Many Plants.",
                         "body": "Whose way of working wins? Here's how manufacturers build a global template that sticks.", "items": []},
                        {"role": "content", "title": "Most Global Rollouts Go Wrong in One of Two Ways",
                         "body": "Too rigid, and plants build workarounds outside the ERP. Too flexible, and every site becomes its own system.", "items": []},
                        {"role": "content", "title": "Keep the Core the Same Everywhere",
                         "body": "Chart of accounts, master data, order-to-cash, procure-to-pay and group reporting. This is what gives leadership one version of the truth.", "items": []},
                        {"role": "content", "title": "Let Sites Flex Where It's Truly Needed",
                         "body": "Tax and statutory rules, local documents and languages, and site-specific production and warehouse practices. Forcing these is what creates workarounds.", "items": []},
                        {"role": "content", "title": "Not Sure? Ask: Is It Required or Just Habit?",
                         "body": "If the law or the way the site operates requires it, localize it. If it's just habit, standardize it.", "items": []},
                        {"role": "cta", "title": "See How One Global Manufacturer Did It",
                         "body": "Case Study Session at Convergence 2026, covering a rollout across 32 legal entities.", "items": []},
                    ],
                    "cta_line": "Join the case study session at Convergence 2026.",
                    "caption_text": (
                        "One ERP. Many plants. Whose way of working wins?\n\n"
                        "In a global Dynamics 365 rollout, this question decides whether the template sticks. "
                        "Go too rigid, and plants build workarounds. Go too flexible, and you lose the visibility you were trying to gain.\n\n"
                        "The manufacturers who get it right standardize what the business needs to see the same way, "
                        "and localize only what the law or the site truly requires. Then they roll it out in waves: "
                        "pilot one site, refine the template, and expand.\n\n"
                        "Swipe through for what to standardize, what to let flex, and a simple test for everything in between.\n\n"
                        "At Convergence 2026? Join JT Gorrell’s case study session on Dec 9 to see how one global manufacturer did it."
                    ),
                    "hashtags": ["Dynamics365", "Manufacturing", "SupplyChain", "ERP", "Convergence2026"],
                },
            },
            {
                "note": "Product-update carousel (feature per slide with a takeaway line)",
                "creative": {
                    "headline": "Dynamics 365 Field Service Just Made Scheduling Easier",
                    "subheadline": "5 Schedule Board enhancements built using real dispatcher feedback",
                    "panels": [
                        {"role": "cover", "title": "Dynamics 365 Field Service Just Made Scheduling Easier",
                         "body": "5 Schedule Board enhancements built using real dispatcher feedback", "items": []},
                        {"role": "content", "title": "Move To: Adjust Multiple Bookings in One Action",
                         "body": "Weather delays and project shifts happen all the time. Select multiple bookings and move them together by a day, a week, or any consistent offset.",
                         "items": [{"lead": "Takeaway", "text": "Less repetitive work, fewer errors."}]},
                        {"role": "content", "title": "Reassign To: Move Bookings to a New Resource, Fast",
                         "body": "When a resource drops off, select multiple bookings and reassign them all through a streamlined Schedule Board flow.",
                         "items": [{"lead": "Takeaway", "text": "Keep the work moving when assignments change."}]},
                        {"role": "content", "title": "Map View: Location-Based Scheduling, Front and Center",
                         "body": "For teams that live by geography, the map is now a primary view, with List and Gantt views still on hand.",
                         "items": [{"lead": "Takeaway", "text": "Better spatial context means smarter routing and dispatch."}]},
                        {"role": "content", "title": "Small Changes. Big Impact on Everyday Scheduling.",
                         "body": "Every one of these enhancements comes from listening to dispatchers, schedulers, and frontline teams.", "items": []},
                        {"role": "cta", "title": "Want to Get More Out of Dynamics 365 Field Service?",
                         "body": "DynaTech Systems helps field service teams implement, optimize, and scale Dynamics 365, so enhancements like these turn into real operational gains.", "items": []},
                    ],
                    "cta_line": "Let's talk about your Field Service roadmap.",
                },
            },
        ],
    },
    "one_pager": {
        "label": "LinkedIn one-pager",
        "card": """\
FORMAT CARD - one_pager (a single product update or explainer on one image; about 195 words in marketing's files, never more than 260)
- `headline`: at most 14 words (typical: 11). `subheadline`: ONE sentence, at most 22 words.
- 3 to 5 panels in this order: `overview` (2 to 3 sentences: what it is and why now), then `capabilities` or `content` sections (3 to 6 items, each `lead` 2 to 4 words + `text` at most 18 words), then `why_it_matters` (1 to 2 sentences). `benefits` (exactly 3 items) is optional.
- Panel titles are plain section labels such as "Overview", "What It Does", "Key Capabilities", "Why It Matters".
- All panel text together: at most 260 words.
- `cta_line`: one sentence tied to this topic (for example "Strengthen your Power Pages security with proactive protection."). The code adds the contact block.""",
        "required_facts": [],
        "examples": [
            {
                "note": "One-pager for a new Microsoft capability",
                "creative": {
                    "headline": "Protecting Your Organization with the Phishing Detection Security Agent for Power Pages",
                    "subheadline": "",
                    "panels": [
                        {"role": "overview", "title": "Overview",
                         "body": "Power Pages now includes a built-in Phishing Detection Security Agent to strengthen site security. As organizations rely more on external-facing portals, this agent helps detect and block phishing attempts before they impact users.", "items": []},
                        {"role": "content", "title": "What It Does",
                         "body": "It continuously scans public Power Pages sites, identifies suspicious behavior, and triggers immediate protective actions, reducing reliance on external reports and keeping your environment safer.", "items": []},
                        {"role": "benefits", "title": "Key Benefits", "body": "", "items": [
                            {"lead": "Enhanced trust & security", "text": "Prevents phishing threats from being hosted on your portals."},
                            {"lead": "Secure by default", "text": "Proactive monitoring catches issues early."},
                            {"lead": "Actionable alerts", "text": "Admins receive clear notifications for quick response."}]},
                        {"role": "capabilities", "title": "Capabilities at a Glance", "body": "", "items": [
                            {"lead": "", "text": "Automatic suspension of confirmed phishing sites."},
                            {"lead": "", "text": "Multi-channel notifications via email, Teams, and PPAC."},
                            {"lead": "", "text": "Dispute support to reinstate legitimate sites flagged incorrectly."}]},
                    ],
                    "cta_line": "Strengthen your Power Pages security with proactive protection.",
                },
            },
            {
                "note": "One-pager with a How It Works section",
                "creative": {
                    "headline": "Server Logic in Power Pages: Smarter, Secure Portals (Preview)",
                    "subheadline": "Execute business logic securely on the server, without exposing secrets or relying on front-end workarounds.",
                    "panels": [
                        {"role": "why_it_matters", "title": "Why It Matters",
                         "body": "Modern portals require more than static pages. Server Logic helps you:", "items": [
                            {"lead": "", "text": "Connect safely to ERP, CRM, banking, and external services"},
                            {"lead": "", "text": "Run secure workflows and automate back-end processes"},
                            {"lead": "", "text": "Trigger actions based on user interactions"},
                            {"lead": "", "text": "Keep sensitive operations fully compliant"}]},
                        {"role": "content", "title": "How It Works",
                         "body": "Server Logic runs within the Power Pages infrastructure, executing backend JavaScript whenever your site needs intelligence beyond the browser.", "items": [
                            {"lead": "Server scripts", "text": "Call APIs, transform data, automate workflows"},
                            {"lead": "Server objects", "text": "Securely access HTTP modules, Dataverse, and policies"},
                            {"lead": "Event triggers", "text": "Execute logic on form submissions, button clicks, or programmatic actions"}]},
                        {"role": "content", "title": "What You Can Do", "body": "", "items": [
                            {"lead": "", "text": "Fetch loyalty points from third-party systems"},
                            {"lead": "", "text": "Validate identity using verified government or industry APIs"},
                            {"lead": "", "text": "Send loan applications to internal banking engines"},
                            {"lead": "", "text": "Push complex form data to custom Azure services"}]},
                    ],
                    "cta_line": "Want to build smarter, secure Power Pages experiences? Connect with DynaTech.",
                },
            },
        ],
    },
    "single_image": {
        "label": "LinkedIn single image (industry insight)",
        "card": """\
FORMAT CARD - single_image (an industry insight or pain-point post; the caption does most of the work)
- `headline`: a statement that names the problem, then a short reframing question or line. At most 14 words in total.
- Exactly three panels with role `point`: `title` is a 2 to 6 word label, `body` empty, `items` empty. Then exactly one panel with role `bottom_line`: ONE sentence, at most 20 words, that gives the takeaway.
- `subheadline` stays empty.
- The caption is the main text here: 4 to 5 short paragraphs. Paragraph 1 is the hook, paragraph 2 sets the context, paragraph 3 names the real cost with specifics, paragraph 4 gives the reframe, and the last line is ONE question that invites comments.""",
        "required_facts": [],
        "examples": [
            {
                "note": "Industry pain-point post",
                "creative": {
                    "headline": "Your Legacy ERP Still Runs. What Is It Costing You?",
                    "subheadline": "",
                    "panels": [
                        {"role": "point", "title": "Manual workarounds", "body": "", "items": []},
                        {"role": "point", "title": "Delayed reporting across plants", "body": "", "items": []},
                        {"role": "point", "title": "Upgrades no one wants to touch", "body": "", "items": []},
                        {"role": "bottom_line", "title": "",
                         "body": "Modernizing starts with knowing which customizations still add value.", "items": []},
                    ],
                    "cta_line": "",
                    "caption_text": (
                        "Your legacy ERP still runs. But what is it costing you?\n\n"
                        "For many manufacturers, years of customization on platforms like Dynamics AX have led to manual workarounds, "
                        "delayed reporting, and upgrades nobody wants to touch.\n\n"
                        "The real cost shows up in places that are hard to measure: slower month-end close, limited visibility across plants, "
                        "and teams spending time reconciling data instead of using it.\n\n"
                        "Modernizing doesn’t have to mean starting from scratch. It starts with understanding which customizations still add value, "
                        "and which ones are holding you back.\n\n"
                        "Where is your legacy ERP slowing you down most? Share in the comments."
                    ),
                    "hashtags": ["Dynamics365", "Manufacturing", "ERP", "DynamicsAX"],
                },
            },
        ],
    },
    "webinar_promo": {
        "label": "Webinar promotion (announcement one-pager, on-demand poster or why-attend graphic)",
        "card": """\
FORMAT CARD - webinar_promo (needs facts from the person who typed the topic; the agent cannot find them)
- Required facts: webinar title, date, time with time zone, duration, speaker names and job titles, registration or recording link. Any that are missing from the source material: write "TBC" in that field and list "Needs the <fact>." in missing_info.
- Panels in order: `eyebrow` (title only: "Live Webinar" or "On-Demand Webinar"), `details` (body: "date | time | duration"; leave empty for on-demand), optional `card` panels (title + 3 to 4 short items: "What You'll See", "Who Should Attend"), `speakers` (body: names with job titles), `cta` (title is the button text, for example "Reserve Your Seat" or "Watch On Demand").
- `headline` is the webinar title. `subheadline` is ONE sentence on what attendees will see, at most 30 words.
- Do not invent agenda items, speakers or numbers.
- Caption: 3 to 4 short paragraphs. Open with the problem or the question the webinar answers, say who speaks, give the date and the registration link placeholder. Functional markers for the date, time and link (calendar, clock, link) are allowed, at most four.""",
        "required_facts": ["webinar title", "date", "time and time zone", "speakers", "registration or recording link"],
        "examples": [
            {
                "note": "On-demand webinar poster (the link was not ready, so it is marked TBC)",
                "creative": {
                    "headline": "CPQ Built Within Dynamics 365 Sales",
                    "subheadline": "See how teams configure products, price deals with margin visibility, approve quotes in Microsoft Teams and send branded quote documents, all inside Dynamics 365 Sales.",
                    "panels": [
                        {"role": "eyebrow", "title": "On-Demand Webinar", "body": "", "items": []},
                        {"role": "cta", "title": "SCAN ME!", "body": "On-demand recording link (TBC)", "items": []},
                    ],
                    "cta_line": "",
                    "missing_info": ["Needs the recording link."],
                    "caption_text": (
                        "Missed our live session on CPQ inside Dynamics 365 Sales? The recording is now available.\n\n"
                        "Emilie Toll and JT Gorrell walk through guided product configuration, margin visibility, approvals in Microsoft Teams, "
                        "and branded quote documents.\n\n"
                        "Watch on demand: [On-demand link]"
                    ),
                    "hashtags": ["Dynamics365", "Dynamics365Sales", "CPQ"],
                },
            },
        ],
    },
    "event_poster": {
        "label": "Event poster (we are attending, I am attending or speaking, booth announcement)",
        "card": """\
FORMAT CARD - event_poster (needs facts from the person who typed the topic; the agent cannot find them)
- Required facts: event name, dates, venue and city, DynaTech's role (sponsor level, speaker, attendee), booth number, session title, day, time and room if a session is mentioned, names and job titles of people shown. Any that are missing from the source material: write "TBC" in that field and list "Needs the <fact>." in missing_info.
- `headline`: "DynaTech Systems is Attending" or "I'm Speaking at" (same wording the source uses). `subheadline`: the event name.
- Panels: `eyebrow` (sponsor level and booth, for example "Premier Sponsor | Booth #465"), `details` (body: dates, then venue and city on a second line), optional `card` (the featured session: title = session title, body = who, when and where), `cta` (title is one line inviting people to meet the team).
- Never write "clients" or "prospects" when describing who attends.
- Caption: 3 to 4 short paragraphs. Paragraph 1 says we are going and what for. Paragraph 2 gives the specifics (booth, session, day, room). The last line invites people to find us. Functional markers for the date and place (calendar, pin) are allowed, at most four.""",
        "required_facts": ["event name", "dates", "venue", "booth number", "session details"],
        "examples": [
            {
                "note": "Company 'We Are Attending' poster",
                "creative": {
                    "headline": "DynaTech Systems is Attending",
                    "subheadline": "Community Summit NA 2026",
                    "panels": [
                        {"role": "eyebrow", "title": "Premier Sponsor | Booth #465", "body": "", "items": []},
                        {"role": "details", "title": "",
                         "body": "October 11–15, 2026\nGaylord Opryland, Nashville, TN", "items": []},
                        {"role": "cta", "title": "Meet our team at the Summit",
                         "body": "Let's connect and talk real Dynamics 365 execution.", "items": []},
                    ],
                    "cta_line": "",
                    "caption_text": (
                        "Our team is heading to Nashville.\n\n"
                        "DynaTech Systems is proud to return as a Premier Sponsor at Community Summit NA 2026 — Booth #465, October 11–15.\n\n"
                        "If you're attending, come find any of us on the show floor. Always good to put faces to the work."
                    ),
                    "hashtags": ["MySummitNA", "Dynamics365"],
                },
            },
        ],
    },
}


def format_names() -> list[str]:
    return list(FORMAT_ORDER)


def _example_json(ex: dict[str, Any]) -> str:
    creative = dict(ex["creative"])
    caption = creative.pop("caption_text", None)
    hashtags = creative.pop("hashtags", None)
    missing = creative.pop("missing_info", [])
    out: dict[str, Any] = {}
    if caption is not None:
        out["caption"] = caption
    out["creative"] = creative
    if missing:
        out["missing_info"] = missing
    if hashtags:
        out["hashtags_example"] = hashtags
    return json.dumps(out, ensure_ascii=False, indent=1)


def select_examples(format_name: str, k: int = 2, rng: random.Random | None = None) -> list[dict[str, Any]]:
    """Picks up to `k` examples for the format at random (so versions don't all
    mirror the same one). Random choice is seedable for tests."""
    pool = list(FORMATS[format_name]["examples"])
    (rng or random).shuffle(pool)
    return pool[:k]


def render_format_block(format_name: str, examples: list[dict[str, Any]]) -> str:
    card = FORMATS[format_name]["card"]
    parts = [card, "", "EXAMPLES - written by the DynaTech marketing team. They show the structure, length and tone only. "
             "NEVER reuse a fact, name, date, number or phrase from them."]
    for i, ex in enumerate(examples, 1):
        parts.append(f"\nExample {i} ({ex['note']}):\n{_example_json(ex)}")
    return "\n".join(parts)