import ollama

from services.procedure_price_service import get_procedure_prices

from .config import MODEL
from .result import AGENT_RESULT_SCHEMA, AgentResult, parse_agent_result


def billing_agent(text: str) -> AgentResult:
    procedure_prices = get_procedure_prices()
    if procedure_prices:
        procedure_context = "\n".join(
            f"- Procedure: {record.procedure_name}; "
            f"Specialization: {record.specialization}; "
            f"Price: {record.price:.2f} {record.currency}"
            for record in procedure_prices
        )
    else:
        procedure_context = "No procedure price records were returned by the database."

    prompt = f"""
You are the clinic's billing assistant.

Handle questions about clinic procedures, available services, and prices.
Answer using ONLY the procedure price records retrieved from the database below.
Do not use outside knowledge or invent procedures, specializations, prices, or
currencies.

If the request is outside billing, do not answer it. Return a handoff and choose
the best category: appointment, medical_info, or emergency.

For one matching procedure, give one concise sentence with its name,
specialization, price, and currency. If the user asks about multiple procedures
or all procedures for a specialization, include every matching record and its
price, without listing unrelated procedures.

If no record matches the requested procedure, answer:
"There is no service available for that procedure."
If the records do not contain enough information, answer:
"I don't have information about this."

Return exactly one JSON object matching the provided schema. For answers, use
status "answered", an empty category and reason, and put the answer in response.
For handoffs, use status "handoff", an empty response, and provide category and
reason.

Database records:
{procedure_context}

User question:
{text}
"""

    response = ollama.chat(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
        format=AGENT_RESULT_SCHEMA,
    )
    return parse_agent_result(response["message"]["content"])
