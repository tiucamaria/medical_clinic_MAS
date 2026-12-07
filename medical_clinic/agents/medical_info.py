
import ollama

from .memory.rag import retrieve_context
from .config import MODEL
from .result import AGENT_RESULT_SCHEMA, AgentResult, parse_agent_result


_NO_INFORMATION_RESPONSE = (
    "I don't have enough information in the clinic knowledge base "
    "to answer this question."
)


def medical_info_agent(text: str) -> AgentResult:
    context = retrieve_context(text)

    prompt = f"""
You are the clinic's medical information assistant.

If the request is about medical information, answer using ONLY the retrieved
context. If the context lacks the answer, respond that you don't have enough
information, including when no context was retrieved. Do not invent information.

If the request is outside medical information, do not answer it. Return a
handoff and choose the best category: appointment, billing, or emergency.

Return exactly one JSON object matching the provided schema. For answers, use
status "answered", an empty category and reason, and put the answer in response.
For handoffs, use status "handoff", an empty response, and provide category and
reason.

Retrieved context:
{context}

Patient question:
{text}
"""

    response = ollama.chat(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
        format=AGENT_RESULT_SCHEMA,
    )

    return parse_agent_result(response["message"]["content"])
