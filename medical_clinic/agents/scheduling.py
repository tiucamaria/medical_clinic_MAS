import ollama

from calendar_system import get_available_slots

from .config import MODEL


def scheduling_agent(text):
    slots = get_available_slots()

    prompt = f"""
You are a clinic scheduling assistant.

Available doctor slots:

{slots}

User request:
{text}

Suggest and book appropriate slot.
"""

    res = ollama.chat(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
    )

    return res["message"]["content"]
