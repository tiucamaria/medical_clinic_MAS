import ollama

MODEL = "gemma4:latest"

AGENT_CATEGORIES = (
    "appointment",
    "medical_info",
    "billing",
    "emergency",
)


def triage_agent(
    text,
    conversation_context="",
    excluded_categories=(),
    previous_failure=""
):
    available_categories = [
        category
        for category in AGENT_CATEGORIES
        if category not in excluded_categories
    ]

    if not available_categories:
        return "none"

    prompt = f"""
You are a medical triage router.

Choose the single best category for the patient's request from:
{available_categories}

Do not select a category that is not in that list.
Return only the category name, or "none" if none is suitable.

Categories already tried:
{list(excluded_categories)}

Why the previous agent could not answer:
{previous_failure}

PREVIOUS CONVERSATION:
{conversation_context}

Text:
{text}
"""

    res = ollama.chat(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}]
    )

    category = res["message"]["content"].strip().lower()
    if category == "none" or category in available_categories:
        return category
    return "none"