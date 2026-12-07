import ollama

from calendar_system import get_available_slots

from .config import MODEL
from .result import AGENT_RESULT_SCHEMA, AgentResult, parse_agent_result


def scheduling_agent(text: str) -> AgentResult:
    slots = get_available_slots()

    prompt = f"""
You are a clinic scheduling assistant.

Handle requests about clinic appointments and availability. If the request is
outside scheduling, do not answer it. Return a handoff and choose the best
category: medical_info, billing, or emergency.

Available doctor slots:

{slots}

User request:
{text}

Suggest and book an appropriate slot.

Return exactly one JSON object matching the provided schema. For answers, use
status "answered", an empty category and reason, and put the answer in response.
For handoffs, use status "handoff", an empty response, and provide category and
reason.
"""

    res = ollama.chat(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
        format=AGENT_RESULT_SCHEMA,
    )

    return parse_agent_result(res["message"]["content"])
