import json
from datetime import date
from uuid import UUID

import ollama

from agents.agent_result import (
    parse_agent_result,
    unsupported_result,
)
from database.appointments import get_available_appointment_slots
from database.doctors import get_all_doctors
from database.services import get_all_services

MODEL = "gemma4:latest"

SCHEDULING_RESULT_FORMAT = {
    "type": "object",
    "properties": {
        "status": {
            "type": "string",
            "enum": ["answered", "unsupported", "needs_clarification"],
        },
        "answer": {"type": "string"},
        "sources": {
            "type": "array",
            "items": {"type": "string"},
        },
        "slot_search": {
            "anyOf": [
                {"type": "null"},
                {
                    "type": "object",
                    "properties": {
                        "service_id": {"type": "string"},
                        "appointment_date": {
                            "type": "string",
                            "format": "date",
                        },
                        "doctor_id": {
                            "anyOf": [
                                {"type": "string"},
                                {"type": "null"},
                            ],
                        },
                    },
                    "required": [
                        "service_id",
                        "appointment_date",
                        "doctor_id",
                    ],
                    "additionalProperties": False,
                },
            ],
        },
    },
    "required": ["status", "answer", "sources", "slot_search"],
    "additionalProperties": False,
}


def scheduling_agent(text, conversation_context=""):
    doctors = get_all_doctors()
    services = get_all_services()
    doctor_source_ids = {str(doctor[0]) for doctor in doctors}
    service_source_ids = {str(service[0]) for service in services}
    allowed_sources = doctor_source_ids | service_source_ids

    system_prompt = f"""
You are a clinic scheduling assistant.

Today's date is {date.today().isoformat()}.

Available doctors and their specialties:
{doctors}

Available services, duration, and current price:
{services}

Instructions:
- Help the patient find an appropriate doctor and clinic service.
- Do not ask for the reason, cause, or scope of the appointment.
- Ask only for booking information needed to search, such as a service,
  preferred doctor, and appointment date.
- Ask a clarification question if the service or appointment date is missing.
- Do not invent or promise available times. The application checks actual
  availability after you return a search request.
- Return slot_search as null until a service and appointment date are known.
- When they are known, return slot_search with the exact service ID and date.
  Include a doctor ID only if the patient selected a specific doctor; otherwise
  set doctor_id to null.
- Return JSON with keys status, answer, sources, and slot_search.
- Use status "answered" only for information supported by the supplied data.
- Use status "unsupported" when the database cannot answer the request.
- Use status "needs_clarification" when booking information is missing.
- Cite exact doctor or service IDs from the supplied data in sources.
"""

    user_message = f"""
Previous conversation:
{conversation_context}

Current patient message:
{text}
"""

    response = ollama.chat(
        model=MODEL,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        format=SCHEDULING_RESULT_FORMAT,
    )

    try:
        result_data = json.loads(response["message"].get("content"))
    except (KeyError, TypeError, json.JSONDecodeError):
        return unsupported_result("The scheduling agent did not return a valid result.")

    if not isinstance(result_data, dict):
        return unsupported_result("The scheduling agent returned an invalid result.")

    slot_search = result_data.pop("slot_search", None)
    parsed_result = parse_agent_result(
        json.dumps(result_data),
        allowed_sources,
    )
    if slot_search is None or parsed_result["status"] != "answered":
        return parsed_result

    if not isinstance(slot_search, dict):
        return unsupported_result("The scheduling agent returned an invalid slot search.")

    try:
        appointment_date = date.fromisoformat(slot_search["appointment_date"])
        service_id = str(UUID(slot_search["service_id"]))
        doctor_id = (
            str(UUID(slot_search["doctor_id"]))
            if slot_search["doctor_id"] is not None
            else None
        )
    except (KeyError, TypeError, ValueError):
        return unsupported_result("The scheduling agent returned invalid search details.")

    if (
        service_id not in service_source_ids
        or service_id not in parsed_result["sources"]
        or (
            doctor_id is not None
            and (
                doctor_id not in doctor_source_ids
                or doctor_id not in parsed_result["sources"]
            )
        )
    ):
        return unsupported_result(
            "The scheduling agent selected an unverified doctor or service."
        )

    service_name = next(
        service[1]
        for service in services
        if str(service[0]) == service_id
    )
    slots = get_available_appointment_slots(
        service_id=service_id,
        appointment_date=appointment_date,
        doctor_id=doctor_id,
    )

    if not slots:
        return {
            "status": "needs_clarification",
            "answer": (
                f"There are no available {service_name} appointments on "
                f"{appointment_date.isoformat()}. Please choose another date "
                "or doctor."
            ),
            "sources": parsed_result["sources"],
        }

    slot_sources = list(parsed_result["sources"])
    slot_sources.extend(
        str(slot["doctor_id"])
        for slot in slots
        if str(slot["doctor_id"]) not in slot_sources
    )
    return {
        "status": "answered",
        "answer": (
            f"I found {len(slots)} available {service_name} appointment "
            f"slot(s) on {appointment_date.isoformat()}. Select one below "
            "to prepare the booking."
        ),
        "sources": slot_sources,
        "available_slots": slots,
    }
