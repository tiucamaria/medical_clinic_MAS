import json
import logging
import re
from datetime import date, time

import ollama

from services.appointment_service import (
    AmbiguousAppointment,
    AppointmentNotFound,
    AppointmentSlotUnavailable,
    InvalidAppointmentDetails,
    book_appointment,
    cancel_appointment,
    find_appointments_for_cancellation,
    get_available_slots,
)
from .config import MODEL
from .result import AgentResult
from flow_trace import FlowTrace, traced_call

_HANDOFF_CATEGORIES = {"medical_info", "billing", "emergency"}
_LOGGER = logging.getLogger(__name__)
_INVALID_RESPONSE = (
    "I couldn't process that scheduling request just now, so no appointment "
    "was booked. Please try again."
)

_SCHEDULING_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": ["ask", "book", "cancel", "handoff"],
        },
        "response": {"type": "string"},
        "category": {
            "type": "string",
            "enum": ["", "medical_info", "billing", "emergency"],
        },
        "reason": {"type": "string"},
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
        "category",
        "reason",
        "patient_name",
        "phone",
        "doctor_name",
        "appointment_date",
        "appointment_time",
        "specialization",
    ],
    "additionalProperties": False,
}


def _pending_cancellation(
    text: str,
    conversation_context: str,
) -> tuple[str, str, str, str, str] | None:
    if not re.fullmatch(r"\s*YES,\s*CANCEL\s*[.!]?\s*", text, re.IGNORECASE):
        return None

    current_message = f"user: {text}"
    if conversation_context.endswith(current_message):
        conversation_context = conversation_context[: -len(current_message)].rstrip()
    if not conversation_context:
        return None

    messages = re.split(
        r"(?m)(?=^(?:user|assistant): )",
        conversation_context.strip(),
    )
    match = re.fullmatch(
        r"assistant: Confirm cancellation of this appointment:\n"
        r"Patient: (?P<patient_name>[^\r\n]+)\n"
        r"Doctor: (?P<doctor_name>[^\r\n]+)\n"
        r"Specialization: (?P<specialization>[^\r\n]+)\n"
        r"Date: (?P<appointment_date>\d{4}-\d{2}-\d{2})\n"
        r"Time: (?P<appointment_time>\d{2}:\d{2})\n"
        r"Reply exactly: YES, CANCEL",
        messages[-1].strip(),
    )
    if match is None:
        return None
    return (
        match.group("patient_name"),
        match.group("doctor_name"),
        match.group("specialization"),
        match.group("appointment_date"),
        match.group("appointment_time"),
    )


def _format_slots(slots) -> str:
    if not slots:
        return "No available slots were found in the next 30 days."

    return "\n".join(
        f"{slot.doctor_name} ({slot.specialization}), "
        f"{slot.appointment_date.isoformat()} "
        f"at {slot.start_time.strftime('%H:%M')}"
        for slot in slots
    )


def _missing_details_response(
    patient_name: str,
    phone: str,
    doctor_name: str,
    appointment_date: str,
    appointment_time: str,
    slots,
) -> str:
    missing = []
    if not patient_name.strip():
        missing.append("the patient's full name")
    if not phone.strip():
        missing.append("the patient's phone number")
    if not appointment_date.strip():
        missing.append("an appointment date")
    if not doctor_name.strip():
        missing.append("a doctor")
    if not appointment_time.strip():
        missing.append("an appointment time")

    response = "To book the appointment, please provide " + ", ".join(missing) + "."
    if (
        not doctor_name.strip()
        or not appointment_date.strip()
        or not appointment_time.strip()
    ):
        response += f"\n\nAvailable slots:\n{_format_slots(slots)}"
    return response


def _missing_cancellation_details_response(
    patient_name: str,
    appointment_date: str,
    appointment_time: str,
    specialization: str,
) -> str:
    missing = []
    if not patient_name:
        missing.append("the patient's full name")
    if not appointment_date:
        missing.append("the appointment date")
    if not appointment_time:
        missing.append("the appointment time")
    if not specialization:
        missing.append("the medical specialization")
    return "To find the appointment to cancel, please provide " + ", ".join(missing) + "."


def scheduling_agent(
    text: str,
    *,
    conversation_context: str = "",
    trace: FlowTrace | None = None,
) -> AgentResult:
    trace_options = {"trace": trace} if trace is not None else {}
    pending_cancellation = _pending_cancellation(text, conversation_context)
    if pending_cancellation is not None:
        patient_name, doctor_name, specialization, appointment_date, appointment_time = (
            pending_cancellation
        )
        try:
            appointment = cancel_appointment(
                patient_name,
                date.fromisoformat(appointment_date),
                time.fromisoformat(appointment_time),
                specialization,
                doctor_name,
                **trace_options,
            )
        except AppointmentNotFound:
            return AgentResult(
                status="answered",
                response=(
                    "I couldn't find that upcoming appointment, so nothing "
                    "was cancelled. Please check the details or contact the clinic."
                ),
            )
        except AmbiguousAppointment:
            return AgentResult(
                status="answered",
                response=(
                    "More than one appointment still matches those details, "
                    "so nothing was cancelled. Please contact the clinic to "
                    "avoid cancelling the wrong appointment."
                ),
            )
        except InvalidAppointmentDetails as error:
            return AgentResult(status="answered", response=str(error))
        return AgentResult(
            status="answered",
            response=(
                f"The {appointment.specialization} appointment with "
                f"{appointment.doctor_name} on "
                f"{appointment.appointment_date.isoformat()} at "
                f"{appointment.start_time.strftime('%H:%M')} has been cancelled."
            ),
        )

    slots = get_available_slots(**trace_options)
    prompt = f"""
You are the clinic's appointment scheduling assistant.

For a new booking, use the recent conversation to collect the patient's full
name and phone number, plus a specific date, doctor, and time for an available
slot.

For cancellation, collect the patient's full name, appointment date, exact
time, and medical specialization. Do not request an appointment ID or phone
number. If those details match more than one appointment, ask for the doctor's
name to disambiguate. Never cancel immediately: the application verifies the
match and asks the patient to confirm the displayed appointment. Return
appointment_date as YYYY-MM-DD and appointment_time as 24-hour HH:MM.

Do not invent a slot or choose one for the patient. For a booking, use the
specific doctor, date, and time requested or selected by the patient. The
database validates that exact slot, even if it is not shown in the sample
availability below. Ask a concise follow-up question for missing details. If
the patient asks only about availability, show relevant options and ask which
one they want. Only choose action "book" when the patient explicitly requested
an appointment and all required details are present. Never claim a booking
succeeded; the application confirms it only after the database insert succeeds.

If the request is outside appointment scheduling, choose action "handoff" and
select medical_info or billing. Use emergency only if the user describes an
urgent medical situation. If no slots are listed, ask about a later date or
preferred doctor/time; lack of availability is not an emergency.

Return one JSON object matching the supplied schema.

Recent conversation:
{conversation_context or "No earlier messages."}

Current user message:
{text}

Current date:
{date.today().isoformat()}

Available database slots:
{_format_slots(slots)}
"""

    response = traced_call(
        trace,
        "Ollama chat (appointment scheduling)",
        {
            "model": MODEL,
            "prompt": prompt,
            "format": _SCHEDULING_SCHEMA,
            "think": False,
        },
        lambda: ollama.chat(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            format=_SCHEDULING_SCHEMA,
            think=False,
        ),
    )
    content = response["message"]["content"]
    if not isinstance(content, str) or not content.strip():
        _LOGGER.error("Scheduling model returned an empty response.")
        return AgentResult(status="answered", response=_INVALID_RESPONSE)

    try:
        decision = json.loads(content)
    except json.JSONDecodeError as error:
        _LOGGER.error("Scheduling model returned invalid JSON: %s", error)
        return AgentResult(status="answered", response=_INVALID_RESPONSE)

    if not isinstance(decision, dict):
        _LOGGER.error("Scheduling model response was not a JSON object.")
        return AgentResult(status="answered", response=_INVALID_RESPONSE)

    action = decision.get("action")
    if action == "handoff":
        category = decision.get("category")
        reason = decision.get("reason")
        if (
            not isinstance(category, str)
            or category not in _HANDOFF_CATEGORIES
            or not isinstance(reason, str)
            or not reason.strip()
        ):
            _LOGGER.error("Scheduling model returned an invalid handoff.")
            return AgentResult(status="answered", response=_INVALID_RESPONSE)
        return AgentResult(
            status="handoff",
            category=category,
            reason=reason.strip(),
        )

    if action == "ask":
        answer = decision.get("response")
        if not isinstance(answer, str) or not answer.strip():
            _LOGGER.error("Scheduling model returned an empty follow-up question.")
            return AgentResult(status="answered", response=_INVALID_RESPONSE)
        return AgentResult(status="answered", response=answer.strip())

    if action == "cancel":
        patient_name = decision.get("patient_name", "")
        appointment_date = decision.get("appointment_date", "")
        appointment_time = decision.get("appointment_time", "")
        specialization = decision.get("specialization", "")
        doctor_name = decision.get("doctor_name", "")
        patient_name = patient_name.strip() if isinstance(patient_name, str) else ""
        appointment_date = (
            appointment_date.strip()
            if isinstance(appointment_date, str)
            else ""
        )
        appointment_time = (
            appointment_time.strip()
            if isinstance(appointment_time, str)
            else ""
        )
        specialization = (
            specialization.strip()
            if isinstance(specialization, str)
            else ""
        )
        doctor_name = doctor_name.strip() if isinstance(doctor_name, str) else ""
        if (
            not patient_name
            or not appointment_date
            or not appointment_time
            or not specialization
        ):
            return AgentResult(
                status="answered",
                response=_missing_cancellation_details_response(
                    patient_name,
                    appointment_date,
                    appointment_time,
                    specialization,
                ),
            )
        try:
            selected_date = date.fromisoformat(appointment_date)
            selected_time = time.fromisoformat(appointment_time)
            appointments = find_appointments_for_cancellation(
                patient_name,
                selected_date,
                selected_time,
                specialization,
                doctor_name,
                **trace_options,
            )
        except ValueError:
            return AgentResult(
                status="answered",
                response=(
                    "Please provide the appointment date as YYYY-MM-DD and "
                    "the time in 24-hour HH:MM format."
                ),
            )
        except InvalidAppointmentDetails as error:
            return AgentResult(status="answered", response=str(error))
        if not appointments:
            return AgentResult(
                status="answered",
                response=(
                    "I couldn't find an upcoming appointment matching those "
                    "details. Please check the patient's name, date, time, "
                    "and specialization."
                ),
            )
        if len(appointments) > 1:
            doctors = list(dict.fromkeys(item.doctor_name for item in appointments))
            if len(doctors) > 1:
                options = ", ".join(doctors)
                return AgentResult(
                    status="answered",
                    response=(
                        "More than one appointment matches those details. "
                        f"Which doctor should I cancel it with: {options}?"
                    ),
                )
            return AgentResult(
                status="answered",
                response=(
                    "More than one appointment matches those details, so I "
                    "can't safely choose one. Please contact the clinic."
                ),
            )

        appointment = appointments[0]
        patient_name = " ".join(appointment.patient_name.split())
        doctor_name = " ".join(appointment.doctor_name.split())
        specialization = " ".join(appointment.specialization.split())
        return AgentResult(
            status="answered",
            response=(
                "Confirm cancellation of this appointment:\n"
                f"Patient: {patient_name}\n"
                f"Doctor: {doctor_name}\n"
                f"Specialization: {specialization}\n"
                f"Date: {appointment.appointment_date.isoformat()}\n"
                f"Time: {appointment.start_time.strftime('%H:%M')}\n"
                "Reply exactly: YES, CANCEL"
            ),
        )

    if action != "book":
        _LOGGER.error("Scheduling model returned an invalid action.")
        return AgentResult(status="answered", response=_INVALID_RESPONSE)

    patient_name = decision.get("patient_name", "")
    phone = decision.get("phone", "")
    doctor_name = decision.get("doctor_name", "")
    appointment_date = decision.get("appointment_date", "")
    appointment_time = decision.get("appointment_time", "")
    patient_name = patient_name.strip() if isinstance(patient_name, str) else ""
    phone = phone.strip() if isinstance(phone, str) else ""
    doctor_name = doctor_name.strip() if isinstance(doctor_name, str) else ""
    appointment_date = (
        appointment_date.strip()
        if isinstance(appointment_date, str)
        else ""
    )
    appointment_time = (
        appointment_time.strip()
        if isinstance(appointment_time, str)
        else ""
    )
    if (
        not patient_name
        or not phone
        or not doctor_name
        or not appointment_date
        or not appointment_time
    ):
        return AgentResult(
            status="answered",
            response=_missing_details_response(
                patient_name,
                phone,
                doctor_name,
                appointment_date,
                appointment_time,
                slots,
            ),
        )

    try:
        selected_date = date.fromisoformat(appointment_date)
        selected_time = time.fromisoformat(appointment_time)
    except ValueError:
        return AgentResult(
            status="answered",
            response=(
                "I couldn't understand that date or time. Please choose a "
                "specific available option:\n\n"
                f"{_format_slots(slots)}"
            ),
        )

    try:
        booking = book_appointment(
            patient_name,
            phone,
            doctor_name,
            selected_date,
            selected_time,
            **trace_options,
        )
    except InvalidAppointmentDetails as error:
        return AgentResult(status="answered", response=str(error))
    except AppointmentSlotUnavailable:
        return AgentResult(
            status="answered",
            response=(
                "That doctor, date, and time are not available. Please choose "
                "another option:\n\n"
                f"{_format_slots(get_available_slots(**trace_options))}"
            ),
        )

    return AgentResult(
        status="answered",
        response=(
            f"Your appointment is booked with {booking.doctor_name} "
            f"({booking.specialization}) on "
            f"{booking.appointment_date.isoformat()} at "
            f"{booking.start_time.strftime('%H:%M')}. "
            f"Confirmation number: {booking.appointment_id}."
        ),
    )
