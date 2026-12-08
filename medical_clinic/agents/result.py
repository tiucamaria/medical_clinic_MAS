import json
from dataclasses import dataclass
from typing import Literal, Optional

AgentCategory = Literal["appointment", "medical_info", "billing", "emergency"]
AgentStatus = Literal["answered", "handoff"]

_CATEGORIES = {"appointment", "medical_info", "billing", "emergency"}


class InvalidAgentResponse(ValueError):
    pass


AGENT_RESULT_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["answered", "handoff"]},
        "response": {"type": "string"},
        "category": {
            "type": "string",
            "enum": ["", "appointment", "medical_info", "billing", "emergency"],
        },
        "reason": {"type": "string"},
    },
    "required": ["status", "response", "category", "reason"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class AgentResult:
    status: AgentStatus
    response: str = ""
    category: Optional[AgentCategory] = None
    reason: str = ""


def parse_agent_result(content: str) -> AgentResult:
    try:
        result = json.loads(content)
    except json.JSONDecodeError as error:
        raise InvalidAgentResponse("Agent response must be valid JSON.") from error
    if not isinstance(result, dict):
        raise InvalidAgentResponse("Agent response must be a JSON object.")

    status = result.get("status")
    if status == "answered":
        response = result.get("response")
        if not isinstance(response, str) or not response.strip():
            raise InvalidAgentResponse(
                "Answered agent response must include a response."
            )
        return AgentResult(status="answered", response=response.strip())

    if status == "handoff":
        category = result.get("category")
        reason = result.get("reason")
        if not isinstance(category, str) or category not in _CATEGORIES:
            raise InvalidAgentResponse(
                "Handoff agent response has an invalid category."
            )
        if not isinstance(reason, str) or not reason.strip():
            raise InvalidAgentResponse(
                "Handoff agent response must include a reason."
            )
        return AgentResult(
            status="handoff",
            category=category,
            reason=reason.strip(),
        )

    raise InvalidAgentResponse(
        f"Agent response has an invalid status: {status!r}."
    )
