import json
import logging
from datetime import date, time
from typing import Mapping, Sequence

import ollama

from services.appointment_service import (
    AmbiguousAppointment,
    AppointmentNotFound,
    AppointmentSlotUnavailable,
    InvalidAppointmentDetails,
    AvailableSlot,
    book_appointment,
    cancel_appointment,
    find_appointments_for_cancellation,
    get_available_slots,
)
from services.procedure_price_service import ProcedurePrice, get_procedure_prices

from .appointment_context import pending_cancellation_details
from .config import MODEL
from .memory.rag import retrieve_context

_LOGGER = logging.getLogger(__name__)
_INVALID_RESPONSE = (
    "I couldn't process that request just now. Please try again."
)
EMERGENCY_RESPONSE = (
    "This may be a medical emergency. Contact local emergency services "
    "immediately or go to the nearest emergency department."
)

_SINGLE_AGENT_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": ["answer", "ask", "book", "cancel", "emergency"],
        },
        "response": {"type": "string"},
        "patient_name": {"type": "string"},
        "phone": {"type": "string"},
        "doctor_name": {"type": "string"},
        "appointment_date": {"type": "string"},
        "appointment_time": {"type": "string"},
        "specialization": {"type": "string"},
    },
    "required": [
        "action",
        "response",
        "patient_name",
        "phone",
        "doctor_name",
        "appointment_date",
        "appointment_time",
        "specialization",
    ],
    "additionalProperties": False,
}


def _format_conversation_context(
    messages: Sequence[Mapping[str, str]],
) -> str:
    return "\n".join(
        f"{message.get('role')}: {message.get('content')}"
        for message in messages[-10:]
        if message.get("role") in {"user", "assistant"}
        and isinstance(message.get("content"), str)
    )


def _format_slots(slots: Sequence[AvailableSlot]) -> str:
    if not slots:
        return "No available slots were found in the next 30 days."

    return "\n".join(
        f"{slot.doctor_name} ({slot.specialization}), "
        f"{slot.appointment_date.isoformat()} "
        f"at {slot.start_time.strftime('%H:%M')}"
        for slot in slots
    )


def _format_prices(prices: Sequence[ProcedurePrice]) -> str:
    if not prices:
        return "No procedure price records were returned by the database."

    return "\n".join(
        f"- {price.procedure_name} ({price.specialization}): "
        f"{price.price:.2f} {price.currency}"
        for price in prices
    )


def _field(decision: Mapping[str, object], name: str) -> str:
    value = decision.get(name, "")
    return value.strip() if isinstance(value, str) else ""


def _cancel_confirmed_appointment(
    details: tuple[str, str, str, str, str],
) -> str:
    patient_name, doctor_name, specialization, appointment_date, appointment_time = (
        details
    )
    try:
        selected_date = date.fromisoformat(appointment_date)
        selected_time = time.fromisoformat(appointment_time)
    except ValueError:
        return (
            "I couldn't read the appointment date or time from the confirmation. "
            "Please restart the cancellation request."
        )

    try:
        appointment = cancel_appointment(
            patient_name,
            selected_date,
            selected_time,
            specialization,
            doctor_name,
        )
    except AppointmentNotFound:
        return (
            "I couldn't find that upcoming appointment, so nothing was cancelled. "
            "Please check the details or contact the clinic."
        )
    except AmbiguousAppointment:
        return (
            "More than one appointment still matches those details, so nothing "
            "was cancelled. Please contact the clinic to avoid cancelling the "
            "wrong appointment."
        )
    except InvalidAppointmentDetails as error:
        return str(error)

    return (
        f"The {appointment.specialization} appointment with "
        f"{appointment.doctor_name} on "
        f"{appointment.appointment_date.isoformat()} at "
        f"{appointment.start_time.strftime('%H:%M')} has been cancelled."
    )


def _cancel_request(decision: Mapping[str, object]) -> str:
    patient_name = _field(decision, "patient_name")
    appointment_date = _field(decision, "appointment_date")
    appointment_time = _field(decision, "appointment_time")
    specialization = _field(decision, "specialization")
    doctor_name = _field(decision, "doctor_name")

    missing = []
    if not patient_name:
        missing.append("the patient's full name")
    if not appointment_date:
        missing.append("the appointment date")
    if not appointment_time:
        missing.append("the appointment time")
    if not specialization:
        missing.append("the medical specialization")
    if missing:
        return "To find the appointment to cancel, please provide " + ", ".join(
            missing
        ) + "."

    try:
        selected_date = date.fromisoformat(appointment_date)
        selected_time = time.fromisoformat(appointment_time)
    except ValueError:
        return (
            "Please provide the appointment date as YYYY-MM-DD and the time "
            "in 24-hour HH:MM format."
        )

    try:
        appointments = find_appointments_for_cancellation(
            patient_name,
            selected_date,
            selected_time,
            specialization,
            doctor_name,
        )
    except InvalidAppointmentDetails as error:
        return str(error)

    if not appointments:
        return (
            "I couldn't find an upcoming appointment matching those details. "
            "Please check the patient's name, date, time, and specialization."
        )
    if len(appointments) > 1:
        doctors = list(dict.fromkeys(item.doctor_name for item in appointments))
        if len(doctors) > 1:
            return (
                "More than one appointment matches those details. Which doctor "
                f"should I cancel it with: {', '.join(doctors)}?"
            )
        return (
            "More than one appointment matches those details, so I can't safely "
            "choose one. Please contact the clinic."
        )

    appointment = appointments[0]
    return (
        "Confirm cancellation of this appointment:\n"
        f"Patient: {' '.join(appointment.patient_name.split())}\n"
        f"Doctor: {' '.join(appointment.doctor_name.split())}\n"
        f"Specialization: {' '.join(appointment.specialization.split())}\n"
        f"Date: {appointment.appointment_date.isoformat()}\n"
        f"Time: {appointment.start_time.strftime('%H:%M')}\n"
        "Reply exactly: YES, CANCEL"
    )


def _book_request(
    decision: Mapping[str, object],
    slots: Sequence[AvailableSlot],
) -> str:
    patient_name = _field(decision, "patient_name")
    phone = _field(decision, "phone")
    doctor_name = _field(decision, "doctor_name")
    appointment_date = _field(decision, "appointment_date")
    appointment_time = _field(decision, "appointment_time")

    missing = []
    if not patient_name:
        missing.append("the patient's full name")
    if not phone:
        missing.append("the patient's phone number")
    if not appointment_date:
        missing.append("an appointment date")
    if not doctor_name:
        missing.append("a doctor")
    if not appointment_time:
        missing.append("an appointment time")
    if missing:
        return (
            "To book the appointment, please provide "
            + ", ".join(missing)
            + f".\n\nAvailable slots:\n{_format_slots(slots)}"
        )

    try:
        selected_date = date.fromisoformat(appointment_date)
        selected_time = time.fromisoformat(appointment_time)
    except ValueError:
        return (
            "Please provide the appointment date as YYYY-MM-DD and the time "
            "in 24-hour HH:MM format."
        )

    try:
        appointment = book_appointment(
            patient_name,
            phone,
            doctor_name,
            selected_date,
            selected_time,
        )
    except InvalidAppointmentDetails as error:
        return str(error)
    except AppointmentSlotUnavailable:
        return (
            "That doctor, date, and time are not available. Please choose "
            f"another option:\n\n{_format_slots(get_available_slots())}"
        )

    return (
        f"Your appointment is booked with {appointment.doctor_name} "
        f"({appointment.specialization}) on "
        f"{appointment.appointment_date.isoformat()} at "
        f"{appointment.start_time.strftime('%H:%M')}. "
        f"Confirmation number: {appointment.appointment_id}."
    )


def handle_single_agent_request(
    text: str,
    *,
    conversation_history: Sequence[Mapping[str, str]] = (),
) -> str:
    conversation_context = _format_conversation_context(conversation_history)
    pending_cancellation = pending_cancellation_details(
        text,
        conversation_context,
    )
    if pending_cancellation is not None:
        return _cancel_confirmed_appointment(pending_cancellation)

    medical_context = retrieve_context(text)
    procedure_prices = get_procedure_prices()
    available_slots = get_available_slots()

    prompt = f"""
You are the clinic's single assistant. Handle appointment scheduling,
medical-information questions, billing questions, and emergencies yourself.
Do not hand off to another agent.

Medical information: answer only from the retrieved medical context. If it
doesn't contain the answer, say that the clinic knowledge base doesn't provide
enough information. Do not diagnose or invent medical advice.

Billing: answer only from the procedure price records. Do not invent prices,
services, or currencies.

Appointments: use the available slots below. Ask concise follow-up questions
for missing booking details. Only choose "book" when the patient explicitly
requests a booking and provides their full name, phone, doctor, date, and time.
Never claim a booking succeeded; the application confirms it after the database
insert. For cancellation, gather patient name, date, time, and specialization;
ask for the doctor's name if needed to disambiguate. Never cancel without the
application's explicit confirmation step.

Emergency: if the user may be experiencing a medical emergency, choose
"emergency"; the application will show its fixed emergency guidance.
For unrelated requests, respond briefly that you can help with clinic
appointments, medical information, and billing.

Return one JSON object matching the supplied schema. Use "answer" for completed
answers, "ask" for follow-up questions, "book" for a requested complete booking,
"cancel" for a cancellation lookup, or "emergency" for emergencies. Put
follow-up or answer text in "response". For actions, provide any known booking
or cancellation fields and use empty strings for unknown values. Dates must be
YYYY-MM-DD and appointment times 24-hour HH:MM.

Recent conversation:
{conversation_context or "No earlier messages."}

Current user message:
{text}

Retrieved medical context:
{medical_context or "No medical knowledge-base context was retrieved."}

Procedure price records:
{_format_prices(procedure_prices)}

Available appointment slots:
{_format_slots(available_slots)}
"""

    response = ollama.chat(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
        format=_SINGLE_AGENT_SCHEMA,
        think=False,
    )
    content = response["message"]["content"]
    if not isinstance(content, str) or not content.strip():
        _LOGGER.error("Single agent returned an empty response.")
        return _INVALID_RESPONSE

    try:
        decision = json.loads(content)
    except json.JSONDecodeError as error:
        _LOGGER.error("Single agent returned invalid JSON: %s", error)
        return _INVALID_RESPONSE
    if not isinstance(decision, dict):
        _LOGGER.error("Single agent response was not a JSON object.")
        return _INVALID_RESPONSE

    action = decision.get("action")
    if action == "emergency":
        return EMERGENCY_RESPONSE
    if action in {"answer", "ask"}:
        answer = _field(decision, "response")
        if answer:
            return answer
        _LOGGER.error("Single agent returned an empty answer.")
        return _INVALID_RESPONSE
    if action == "book":
        return _book_request(decision, available_slots)
    if action == "cancel":
        return _cancel_request(decision)

    _LOGGER.error("Single agent returned an invalid action: %r", action)
    return _INVALID_RESPONSE
