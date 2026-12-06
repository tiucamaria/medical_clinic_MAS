
import ollama

from agents.agent_result import (
    AGENT_RESULT_FORMAT,
    parse_agent_result,
    unsupported_result,
)
from database.services import get_all_services

MODEL = "gemma4:latest"


def billing_agent(text,conversation_context=""):

    services = get_all_services()
    if not services:
        return unsupported_result(
            "The database contains no active clinic services."
        )

    sources = {str(service[0]) for service in services}

    prompt = f"""
You are a clinic billing assistant.

Available clinic services and prices:
{services}

Patient request:
{text}

PREVIOUS CONVERSATION:
{conversation_context}

Instructions:
- Use only the supplied database rows to answer.
- Return JSON with keys status, answer, and sources.
- Use status "answered" only when a service row supports the answer.
- For an unsupported question, use status "unsupported".
- Use "needs_clarification" only when a specific patient detail is needed.
- For status "answered", cite one or more exact service IDs from the
  supplied rows in sources.
- Never invent prices.
- The database does not contain insurance information, coverage,
  invoices, or payment records. Do not answer those questions.
- Do not invent invoices or payment information.
- If the requested information is missing from the supplied rows,
  use status "unsupported".
"""

    response = ollama.chat(
        model=MODEL,
        messages=[
            {"role": "user", "content": prompt}
        ],
        format=AGENT_RESULT_FORMAT,
    )

    return parse_agent_result(
        response["message"]["content"],
        sources,
    )
