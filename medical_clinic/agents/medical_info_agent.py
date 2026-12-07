
import ollama

from agents.agent_result import (
    AGENT_RESULT_FORMAT,
    parse_agent_result,
    unsupported_result,
)
from agents.rag import retrieve_context

MODEL = "gemma4:latest"


def medical_info_agent(text, conversation_context=""):

    retrieved = retrieve_context(text)
    documents = retrieved["documents"]
    sources = retrieved["sources"]

    if not documents:
        return unsupported_result(
            "I couldn't find supporting information in the clinic documents."
        )

    prompt = f"""
You are a clinic medical information assistant.

You must use the conversation history to understand
the patient's current question.

CLINIC KNOWLEDGE (RAG):
{documents}

Available source filenames:
{sources}

PREVIOUS CONVERSATION:
{conversation_context}

CURRENT PATIENT QUESTION:
{text}

Instructions:
- Use only the provided clinic knowledge to answer.
- Return JSON with keys status, answer, and sources.
- Use status "answered" only when the documents support the answer.
- For an unsupported question, use status "unsupported".
- Use "needs_clarification" only when a specific patient detail is needed.
- For status "answered", cite one or more exact filenames from the
  available source filenames in sources.
- Use previous conversation to understand follow-up questions.
- Remember information the patient has already provided.
- Do not ask for information that was already provided.
- Do not invent medical facts or clinic policies.
- If the information is not available in the clinic knowledge,
  do not answer from general knowledge.
- Do not diagnose patients or prescribe medication.
- Focus on the patient's current question.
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
        set(sources),
    )
