import re
import unicodedata

import ollama

MODEL = "gemma4:latest"

_BILLING_INTENT_TERMS = {
    "available",
    "billing",
    "charge",
    "charges",
    "cost",
    "costs",
    "costa",
    "fee",
    "fees",
    "invoice",
    "invoices",
    "much",
    "price",
    "prices",
    "pret",
    "pretul",
    "preturi",
    "serviciu",
    "servicii",
    "service",
    "services",
    "offer",
    "offers",
    "procedure",
    "procedures",
    "procedura",
    "proceduri",
}


def triage_agent(
    text,
    *,
    excluded_categories=(),
    suggested_category=None,
    handoff_reason=None,
):
    normalized_text = unicodedata.normalize("NFKD", text.casefold())
    normalized_text = "".join(
        character
        for character in normalized_text
        if not unicodedata.combining(character)
    )
    request_terms = set(re.findall(r"[a-z0-9]+", normalized_text))

    categories = [
        category
        for category in ("appointment", "medical_info", "billing", "emergency")
        if category == "emergency" or category not in excluded_categories
    ]

    feedback = ""
    if handoff_reason or suggested_category:
        feedback = f"""
Previous specialist feedback:
Suggested category: {suggested_category or "none"}
Reason: {handoff_reason or "none"}
"""

    prompt = f"""
You are a medical triage router.

Classify the request these remaining categories:

{", ".join(categories)}

Classify questions about clinic procedures, available services, and prices as
billing, not medical_info. Classify emergency situations as emergency, even if
the user also asks about a price.

Return only category name.

Do not select a category that is not listed above.
{feedback}
Text:
{text}
"""

    res = ollama.chat(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}]
    )

    category = res["message"]["content"].strip().lower()
    if (
        "billing" in categories
        and category != "emergency"
        and request_terms.intersection(_BILLING_INTENT_TERMS)
    ):
        return "billing"

    return category if category in categories else "unknown"