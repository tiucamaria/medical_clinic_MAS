import ollama

from services.procedure_price_service import get_procedure_prices

from .config import MODEL


def billing_agent(text: str) -> str:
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

Answer using ONLY the procedure price records retrieved from the database below.
Do not use outside knowledge or invent procedures, specializations, prices, or
currencies.

For one matching procedure, give one concise sentence with its name,
specialization, price, and currency. If the user asks about multiple procedures
or all procedures for a specialization, include every matching record and its
price, without listing unrelated procedures.

If no record matches the requested procedure, say:
"There is no service available for that procedure."
If the records do not contain enough information, say:
"I don't have information about this."

Database records:
{procedure_context}

User question:
{text}
"""

    response = ollama.chat(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
    )
    return response["message"]["content"].strip()
