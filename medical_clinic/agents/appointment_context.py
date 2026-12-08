import re


def pending_cancellation_details(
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
