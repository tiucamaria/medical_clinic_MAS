from typing import Mapping, Sequence

from . import billing, medical_info, scheduling, triage
from .result import AgentResult

MAX_SPECIALIST_ATTEMPTS = 2

EMERGENCY_RESPONSE = (
    "This may be a medical emergency. Contact local emergency services "
    "immediately or go to the nearest emergency department."
)

UNROUTED_RESPONSE = (
    "I'm sorry, I couldn't route your request. Please rephrase it or ask "
    "about appointments, medical information, or billing."
)


def _format_recent_messages(messages: Sequence[Mapping[str, str]]) -> str:
    return "\n".join(
        f"{message.get('role')}: {message.get('content')}"
        for message in messages[-10:]
        if message.get("role") in {"user", "assistant"}
        and isinstance(message.get("content"), str)
    )


def handle_request(
    text: str,
    *,
    conversation_history: Sequence[Mapping[str, str]] = (),
) -> str:
    attempted_categories = set()
    conversation_context = _format_recent_messages(conversation_history)
    category = triage.triage_agent(
        text,
        conversation_context=conversation_context,
    )

    for attempt in range(MAX_SPECIALIST_ATTEMPTS):
        if category == "emergency":
            return EMERGENCY_RESPONSE

        agents = {
            "appointment": scheduling.scheduling_agent,
            "medical_info": medical_info.medical_info_agent,
            "billing": billing.billing_agent,
        }
        agent = agents.get(category)
        if agent is None or category in attempted_categories:
            return UNROUTED_RESPONSE

        if category == "appointment":
            result = agent(text, conversation_context=conversation_context)
        else:
            result = agent(text)
        if not isinstance(result, AgentResult):
            raise TypeError(f"{category} agent must return an AgentResult.")
        if result.status == "answered":
            return result.response
        if result.category == "emergency":
            return EMERGENCY_RESPONSE

        attempted_categories.add(category)
        if attempt + 1 == MAX_SPECIALIST_ATTEMPTS:
            break

        category = triage.triage_agent(
            text,
            excluded_categories=attempted_categories,
            suggested_category=result.category,
            handoff_reason=result.reason,
            conversation_context=conversation_context,
        )

    return UNROUTED_RESPONSE
