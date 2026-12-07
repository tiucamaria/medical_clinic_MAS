import ollama

from rag import retrieve_context

from .config import MODEL


def medical_info_agent(text):
    context = retrieve_context(text)

    prompt = f"""
You are a medical assistant.

Use ONLY the following clinic knowledge:

{context}

Answer patient question:

{text}
"""

    res = ollama.chat(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
    )

    return res["message"]["content"]
