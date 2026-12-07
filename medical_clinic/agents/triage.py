import re
import unicodedata

import ollama

from flow_trace import FlowTrace, traced_call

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

_APPOINTMENT_CHANGE_TERMS = {
    "cancel",
    "canceled",
    "canceling",
    "cancelled",
    "cancelling",
    "cancellation",
    "postpone",
    "postponed",
    "reschedule",
    "rescheduled",
    "rescheduling",
}


def triage_agent(
    text,
    *,
    excluded_categories=(),
    suggested_category=None,
    handoff_reason=None,
    conversation_context="",
    trace: FlowTrace | None = None,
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
Classify appointment booking, cancellation, and rescheduling requests as
appointment. Use recent conversation context to classify short follow-up
replies in an ongoing appointment flow as appointment requests.

Return only category name.

Do not select a category that is not listed above.
{feedback}
Recent conversation:
{conversation_context or "No earlier messages."}

Text:
{text}
"""

    res = traced_call(
        trace,
        "Ollama chat (triage)",
        {"model": MODEL, "prompt": prompt},
        lambda: ollama.chat(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
        ),
    )

    category = res["message"]["content"].strip().lower()
    if (
        "billing" in categories
        and category != "emergency"
        and request_terms.intersection(_BILLING_INTENT_TERMS)
    ):
        return "billing"

    if (
        "appointment" in categories
        and category != "emergency"
        and request_terms.intersection(_APPOINTMENT_CHANGE_TERMS)
    ):
        return "appointment"

    return category if category in categories else "unknown"