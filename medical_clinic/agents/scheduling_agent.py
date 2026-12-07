import json
import re
from datetime import date, datetime, time
from uuid import UUID

import ollama

from agents.agent_result import (
    parse_agent_result,
    unsupported_result,
)
from database.appointments import (
    get_available_appointment_slots,
    get_patient_appointments,
)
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


_MONTH_PATTERN = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|"
    r"Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|"
    r"Nov(?:ember)?|Dec(?:ember)?)"
)
_EXPLICIT_DATE_PATTERNS = (
    re.compile(r"\b\d{4}-\d{1,2}-\d{1,2}\b"),
    re.compile(
        rf"\b{_MONTH_PATTERN}\s+\d{{1,2}}(?:st|nd|rd|th)?[,]?\s+\d{{4}}\b",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH_PATTERN}[,]?\s+\d{{4}}\b",
        re.IGNORECASE,
    ),
)
_EXPLICIT_TIME_PATTERN = re.compile(
    r"\b(?P<hour>\d{1,2})(?::(?P<minute>[0-5]\d))?"
    r"\s*(?P<meridiem>a\.?m\.?|p\.?m\.?)?\b",
    re.IGNORECASE,
)


def _parse_explicit_date(text):
    matches = [
        (match.start(), match.group())
        for pattern in _EXPLICIT_DATE_PATTERNS
        for match in pattern.finditer(text)
    ]

    for _, value in sorted(matches):
        value = re.sub(
            r"(?<=\d)(?:st|nd|rd|th)\b",
            "",
            value,
            flags=re.IGNORECASE,
        ).replace(",", "")
        for date_format in (
            "%Y-%m-%d",
            "%B %d %Y",
            "%b %d %Y",
            "%d %B %Y",
            "%d %b %Y",
        ):
            try:
                return datetime.strptime(value, date_format).date()
            except ValueError:
                continue

    return None


def _parse_explicit_time(text):
    parsed_times = []
    for match in _EXPLICIT_TIME_PATTERN.finditer(text):
        hour = int(match.group("hour"))
        minute = int(match.group("minute") or 0)
        meridiem = (match.group("meridiem") or "").replace(".", "").lower()

        if meridiem:
            if not 1 <= hour <= 12:
                continue
            hour %= 12
            if meridiem == "pm":
                hour += 12
        elif match.group("minute") is None or hour > 23:
            continue

        parsed_times.append(time(hour, minute))

    unique_times = list(dict.fromkeys(parsed_times))
    return unique_times[0] if len(unique_times) == 1 else None


def _patient_messages(conversation_context):
    return [
        message.strip()
        for message in re.findall(
            r"(?ims)^User:\s*(.*?)(?=^(?:User|Assistant):|\Z)",
            conversation_context,
        )
    ]


def _infer_requested_time(text, conversation_context):
    for message in [text, *reversed(_patient_messages(conversation_context))]:
        requested_time = _parse_explicit_time(message)
        if requested_time is not None:
            return requested_time.isoformat(timespec="minutes")

    return None


def _find_service(texts, services):
    for text in texts:
        normalized_text = text.casefold()
        matches = [
            service
            for service in services
            if service[1].casefold() in normalized_text
        ]
        if matches:
            longest_name_length = max(len(service[1]) for service in matches)
            matches = [
                service
                for service in matches
                if len(service[1]) == longest_name_length
            ]
            return matches[0] if len(matches) == 1 else None

    return None


def _find_requested_doctor(text, previous_patient_messages, doctors):
    patient_messages = [text, *reversed(previous_patient_messages)]
    for message in patient_messages:
        if re.search(
            r"\b(?:all|any)\s+(?:available\s+)?doctors?\b|\bno preference\b",
            message,
            re.IGNORECASE,
        ):
            return None

        normalized_message = message.casefold()
        matches = [
            doctor
            for doctor in doctors
            if f"{doctor[1]} {doctor[2]}".casefold() in normalized_message
        ]
        if matches:
            longest_name_length = max(
                len(f"{doctor[1]} {doctor[2]}")
                for doctor in matches
            )
            matches = [
                doctor
                for doctor in matches
                if len(f"{doctor[1]} {doctor[2]}") == longest_name_length
            ]
            return matches[0][0] if len(matches) == 1 else None

    return None


def _infer_slot_search(text, conversation_context, answer, services, doctors):
    search_context = "\n".join((text, answer))
    normalized_context = search_context.casefold()
    if not any(
        phrase in normalized_context
        for phrase in (
            "availability",
            "available slot",
            "available time",
            "search for available",
            "searching for",
            "find a slot",
            "book an appointment",
            "book appointment",
            "schedule an appointment",
        )
    ):
        return None

    previous_patient_messages = _patient_messages(conversation_context)
    candidate_texts = [
        answer,
        text,
        *reversed(previous_patient_messages),
        conversation_context,
    ]
    service = _find_service(candidate_texts, services)
    appointment_date = None
    for candidate in candidate_texts:
        appointment_date = _parse_explicit_date(candidate)
        if appointment_date is not None:
            break
    if service is None or appointment_date is None:
        return None

    doctor_id = _find_requested_doctor(
        text,
        previous_patient_messages,
        doctors,
    )
    return {
        "service_id": str(service[0]),
        "appointment_date": appointment_date.isoformat(),
        "doctor_id": str(doctor_id) if doctor_id is not None else None,
    }


def scheduling_agent(text, conversation_context="", patient_id=None):
    doctors = get_all_doctors()
    services = get_all_services()
    doctor_source_ids = {str(doctor[0]) for doctor in doctors}
    service_source_ids = {str(service[0]) for service in services}
    allowed_sources = doctor_source_ids | service_source_ids

    existing_appointments = (
        get_patient_appointments(patient_id)
        if patient_id is not None
        else []
    )
    if existing_appointments:
        existing_appointments_text = "\n".join(
            (
                f"- Appointment ID: {appointment[0]}; "
                f"doctor: Dr. {appointment[1]} {appointment[2]}; "
                f"specialty: {appointment[3]}; "
                f"service: {appointment[4]}; "
                f"start: {appointment[5].isoformat()}; "
                f"end: {appointment[6].isoformat()}; "
                f"status: {appointment[7]}"
            )
            for appointment in existing_appointments
        )
    else:
        existing_appointments_text = "No existing appointments."

    system_prompt = f"""
You are a clinic scheduling assistant.

Today's date is {date.today().isoformat()}.

Available doctors and their specialties:
{doctors}

Available services, duration, and current price:
{services}

Existing appointments for the current patient:
{existing_appointments_text}

Instructions:
- Help the patient find an appropriate doctor and clinic service.
- Use the current message and previous conversation together. Reuse any
  service, doctor preference, or date the patient has already provided.
- A request to book or check availability is permission to search for slots.
  Never ask the patient to approve or "proceed" with the search.
- As soon as a service and date are known, return slot_search immediately.
  Do not ask another question or wait for confirmation before searching.
- If service or date is missing, ask for all missing details in one concise
  question. Do not collect them one turn at a time.
- If the patient replies "yes", "proceed", or similar, use the details already
  in the conversation and search immediately.
- A doctor preference is optional. If the patient says "all doctors", "any
  doctor", or has no preference, use a null doctor_id and search all doctors.
- Answer questions about the patient's existing appointments from the supplied
  appointment data, including dates, doctors, services, and statuses.
- Only describe appointments for the current patient.
- For cancellation or rescheduling requests, direct the patient to the
  "Manage appointments" panel. Never claim an appointment was changed.
- Do not invent appointment details or confirmation numbers.
- Do not ask for the reason, cause, or scope of the appointment.
- Ask only for essential missing information: the service and appointment
  date. Do not require a doctor preference.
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

    agent_answer = result_data.get("answer", "")
    if not isinstance(agent_answer, str):
        agent_answer = ""
    slot_search = result_data.pop("slot_search", None)
    parsed_result = parse_agent_result(
        json.dumps(result_data),
        allowed_sources,
    )
    if slot_search is None:
        slot_search = _infer_slot_search(
            text,
            conversation_context,
            agent_answer,
            services,
            doctors,
        )
        if slot_search is None:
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
        or (
            doctor_id is not None
            and doctor_id not in doctor_source_ids
        )
    ):
        return unsupported_result(
            "The scheduling agent selected an unverified doctor or service."
        )

    slot_sources = [service_id]
    if doctor_id is not None:
        slot_sources.append(doctor_id)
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
    requested_time = _infer_requested_time(text, conversation_context)

    if not slots:
        return {
            "status": "needs_clarification",
            "answer": (
                f"There are no available {service_name} appointments on "
                f"{appointment_date.isoformat()}. Please choose another date "
                "or doctor."
            ),
            "sources": slot_sources,
        }

    if requested_time is None:
        answer = (
            f"I found {len(slots)} available {service_name} appointment "
            f"slot(s) on {appointment_date.isoformat()}. Select one below "
            "to prepare the booking."
        )
    else:
        matching_slots = [
            slot
            for slot in slots
            if slot["start_at"].strftime("%H:%M") == requested_time
        ]
        if matching_slots:
            answer = (
                f"The requested time, {requested_time}, is available for "
                f"{service_name}. Review the appointment and confirm below."
            )
        else:
            answer = (
                f"No {service_name} appointments are available at "
                f"{requested_time} on {appointment_date.isoformat()}. "
                f"Here are {len(slots)} other available times."
            )

    slot_sources = list(slot_sources)
    slot_sources.extend(
        str(slot["doctor_id"])
        for slot in slots
        if str(slot["doctor_id"]) not in slot_sources
    )
    return {
        "status": "answered",
        "answer": answer,
        "sources": slot_sources,
        "available_slots": slots,
        "requested_time": requested_time,
    }
