"""Dynatech's scope, from the Marketing team: the product pillars Dynatech posts about and the areas it never posts
about. One list for every agent and for the scope judge. Edit these lists to change the scope; nothing else needs to
change.
"""
from __future__ import annotations

import re

PILLARS: dict[str, list[str]] = {
    "AI": [
        "Copilot Cowork", "Fabric IQ", "Work IQ", "Foundry IQ", "Microsoft Foundry", "MCP Server", "Copilot Studio",
        "Azure OpenAI", "Azure AI Search", "Azure Machine Learning",
    ],
    "Data & BI": [
        "Fabric", "Power BI", "Data Science", "Data Warehouse", "Data Factory", "OneLake", "Data Lake", "Lakehouse",
        "Microsoft Purview", "Real-Time Intelligence", "Data Engineering", "Databases", "Azure Databricks",
        "Azure Cosmos DB", "SQL",
    ],
    "Business Applications": [
        "Marketing", "Sales", "Finance", "SCM", "Commerce", "Dataverse", "Customer Service", "Field Service",
        "Finance & Operations", "Project Operations", "Human Resources", "Customer Insights",
    ],
    "Microsoft Cloud & Low Code": [
        "Azure Infra", "Logic Apps", "Service Bus", "Event Grid", "API Management", "Synapse Analytics",
        "Load Testing", "Functions", "Data Factory", "Power Pages", "Power Automate", "Power Apps", "AI Builder",
        "Azure FHIR", "Azure Kubernetes Service (AKS)", "Azure DevOps",
    ],
    "Security": ["Microsoft Sentinel"],
}

# Every product name once (Data Factory is in two pillars). The judge may only name these.
ALL_PRODUCTS: list[str] = list(dict.fromkeys(p for products in PILLARS.values() for p in products))

# What a pillar's product names mean where they are plain words ("Sales" is the Dynamics 365 app, not sales in general).
PILLAR_NOTES: dict[str, str] = {
    "Business Applications": "the Dynamics 365 apps and Dataverse",
}

# Marketing team: Dynatech does not sell Office / Microsoft 365 services. Spelled out because "Copilot" is easily read
# as Copilot Studio: Copilot in Word or Excel is Microsoft 365 Copilot, a different product.
NOT_SOLD = (
    "Dynatech does not sell Office or Microsoft 365 services. Word, Excel, PowerPoint, Outlook, OneNote, Teams, "
    "OneDrive, Microsoft 365 Copilot (Copilot inside any of those apps) and the Microsoft Copilot app are never in "
    "scope on their own, even when the item is about AI. Copilot Studio is a different product: the tool for building "
    "your own agents. \"Copilot\" on its own, or Copilot in an Office app, is not Copilot Studio."
)

# The kinds of YouTube video (Video Agent; Marketing team, 18 Dec 2026): only videos in which Microsoft itself presents
# its products, services or their updates are kept - never its customers', partners' or people's stories, even when
# such a story is all about a product in scope. The judge names one kind for every video.
VIDEO_KINDS: dict[str, str] = {
    "product update": "Microsoft announces or shows a new or changed feature, a preview, a release or what's new in "
                      "one of its products or services",
    "product or service": "Microsoft presents, explains, demos or teaches its own product or service: an overview, "
                          "a product tour, a demo, a how-to or tips",
    "customer story": "a customer's, partner's or other organisation's story: a case study, success story, "
                      "testimonial, customer review or interview, results or savings, how an organisation uses a "
                      "product",
    "people or community": "a person's own story or career (such as \"Meet the Maker\"), a community spotlight, a "
                           "contest, championship or hackathon",
    "other": "anything else, such as an event promo or recap with no product content, or a vision or corporate piece",
}
KEPT_VIDEO_KINDS: tuple[str, ...] = ("product update", "product or service")

# Out-of-scope areas, spelled as the Marketing team wrote them.
HARDWARE = "Hardware (CPU, GPU, chips, Azure Cobalt-type topics)"
M365_CONSUMER = "Pure Microsoft 365 / Office consumer app topics"
MARKETPLACE = "Microsoft Marketplace / procurement / partner program topics"
CORPORATE_NEWS = "Microsoft corporate news not tied to a product in scope"
EXCLUSIONS: list[str] = [HARDWARE, M365_CONSUMER, MARKETPLACE, CORPORATE_NEWS]

# The excluded areas with a reliable word list. A title naming one of these words is left out without asking the
# model (cheap), and the judge's "in scope" is overruled when its title names one.
EXCLUDED_WORDS: dict[str, list[str]] = {
    HARDWARE: ["CPU", "GPU", "chip", "Cobalt"],
    MARKETPLACE: ["Marketplace", "procurement", "partner program"],
}


def _word_pattern(word: str) -> re.Pattern:
    """Whole word or phrase, case-insensitive, optional plural "s" (chip / chips)."""
    body = r"\s+".join(re.escape(w) for w in word.split())
    return re.compile(rf"(?<![\w]){body}s?(?![\w])", re.IGNORECASE)


_EXCLUDED_PATTERNS = [(area, _word_pattern(w)) for area, words in EXCLUDED_WORDS.items() for w in words]


def excluded_area(*texts: str | None) -> tuple[str, str] | None:
    """(area, matched text) when any text names an excluded word, else None."""
    for text in texts:
        for area, pattern in _EXCLUDED_PATTERNS:
            match = pattern.search(text or "")
            if match:
                return area, match.group(0)
    return None


# Other companies' platforms and products. Marketing's guidelines (21 Dec 2026): "Keep out: ... competitor names and
# logos". The Content Agent keeps them out of every caption, graphic and picture brief, and the Research Agent makes no
# topic whose main subject is one (Marketing's review, 21 Dec 2026). Matched as whole words; the names that are also
# ordinary words only as written (SAP, Infor, Sage, Slack, Snowflake: not "a snowflake schema").
OTHER_PLATFORMS: tuple[str, ...] = (
    "AWS", "Amazon", "Google", "BigQuery", "GCP", "Gemini", "Salesforce", "SAP", "Oracle", "Workday", "NetSuite",
    "ServiceNow", "Snowflake", "Databricks", "Tableau", "Qlik", "Looker", "HubSpot", "Zoho", "Odoo", "Acumatica",
    "Epicor", "Infor", "Sage", "Slack", "ChatGPT",
)
_AS_WRITTEN = frozenset({"SAP", "Infor", "Sage", "Slack", "Snowflake"})
# Microsoft's own services named after another company's product.
_MICROSOFT_SERVICES = re.compile(r"\bAzure\s+Databricks\b", re.IGNORECASE)
_PLATFORM_PATTERNS = [
    (name, re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", 0 if name in _AS_WRITTEN else re.IGNORECASE))
    for name in OTHER_PLATFORMS
]


def other_platforms_in(*texts: str | None) -> list[str]:
    """The other companies' platforms the texts name, each once, in OTHER_PLATFORMS order ("Azure Databricks", a
    Microsoft service, does not count)."""
    text = _MICROSOFT_SERVICES.sub(" ", " \n ".join(t or "" for t in texts))
    return [name for name, pattern in _PLATFORM_PATTERNS if pattern.search(text)]


def pillars_text() -> str:
    """The pillars and their products, one line each, for a prompt."""
    lines = []
    for name, products in PILLARS.items():
        note = f" ({PILLAR_NOTES[name]})" if name in PILLAR_NOTES else ""
        lines.append(f"  - {name}{note}: {', '.join(products)}")
    return "\n".join(lines)
