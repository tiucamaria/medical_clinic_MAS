import logging

from agents.agent_result import unsupported_result
from agents.billing_agent import billing_agent
from agents.escalation_agent import escalation_agent
from agents.medical_info_agent import medical_info_agent
from agents.scheduling_agent import scheduling_agent
from agents.triage_agent import triage_agent
from services.emergency_notification import (
    EmergencyNotificationError,
    send_emergency_alert,
)

logger = logging.getLogger(__name__)

SPECIALIST_CATEGORIES = (
    "appointment",
    "medical_info",
    "billing",
)

NO_DATA_ANSWER = (
    "I couldn't find an answer in the clinic's available information. "
    "Please contact clinic staff for help."
)


def run_agent_workflow(text, conversation_context="", patient_id=None):
    attempted_categories = []
    previous_failure = ""

    for _ in range(len(SPECIALIST_CATEGORIES) + 1):
        excluded_categories = list(attempted_categories)
        if attempted_categories:
            excluded_categories.append("emergency")

        category = triage_agent(
            text,
            conversation_context,
            excluded_categories=excluded_categories,
            previous_failure=previous_failure,
        )

        if category == "emergency" and not attempted_categories:
            try:
                send_emergency_alert(text)
            except EmergencyNotificationError:
                logger.exception("Failed to notify clinic staff by email")
            return escalation_agent(text, conversation_context), ["emergency"]

        if category not in SPECIALIST_CATEGORIES:
            if not attempted_categories:
                break
            category = next(
                (
                    remaining
                    for remaining in SPECIALIST_CATEGORIES
                    if remaining not in attempted_categories
                ),
                None,
            )
            if category is None:
                break

        attempted_categories.append(category)

        if category == "appointment":
            result = scheduling_agent(
                text,
                conversation_context,
                patient_id,
            )
        elif category == "medical_info":
            result = medical_info_agent(text, conversation_context)
        else:
            result = billing_agent(text, conversation_context)

        if result["status"] != "unsupported":
            return result, attempted_categories

        previous_failure = (
            f"{category} could not answer from its data source. "
            f"Reason: {result['answer']}"
        )

    return unsupported_result(NO_DATA_ANSWER), attempted_categories
