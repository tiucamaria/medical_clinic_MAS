from typing import Callable, Mapping, Sequence

from . import billing, medical_info, scheduling, triage
from flow_trace import FlowTrace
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
    trace: FlowTrace | None = None,
) -> str:
    if trace is None:
        return _handle_request(text, conversation_history=conversation_history)

    with trace.track("flow", "Request orchestration", {"input": text}) as event:
        response = _handle_request(
            text,
            conversation_history=conversation_history,
            trace=trace,
        )
        event.output = response
    return response


def _triage(
    text: str,
    conversation_context: str,
    trace: FlowTrace | None,
    *,
    excluded_categories=(),
    suggested_category=None,
    handoff_reason=None,
) -> str:
    kwargs = {
        "excluded_categories": excluded_categories,
        "suggested_category": suggested_category,
        "handoff_reason": handoff_reason,
        "conversation_context": conversation_context,
    }
    if (
        excluded_categories == ()
        and suggested_category is None
        and handoff_reason is None
    ):
        kwargs = {"conversation_context": conversation_context}
    if trace is None:
        return triage.triage_agent(text, **kwargs)

    with trace.track(
        "stage",
        "Triage",
        {
            "input": text,
            "context": conversation_context,
            **kwargs,
        },
    ) as event:
        category = triage.triage_agent(text, trace=trace, **kwargs)
        event.output = category
    return category


def _agent_call(
    category: str,
    agent: Callable[..., AgentResult],
    text: str,
    conversation_context: str,
    trace: FlowTrace | None,
) -> AgentResult:
    if trace is None:
        if category == "appointment":
            result = agent(text, conversation_context=conversation_context)
        else:
            result = agent(text)
        if not isinstance(result, AgentResult):
            raise TypeError(f"{category} agent must return an AgentResult.")
        return result

    with trace.track(
        "agent",
        f"{category} agent",
        {"input": text, "context": conversation_context},
    ) as event:
        if category == "appointment":
            result = agent(
                text,
                conversation_context=conversation_context,
                trace=trace,
            )
        else:
            result = agent(text, trace=trace)
        if not isinstance(result, AgentResult):
            raise TypeError(f"{category} agent must return an AgentResult.")
        event.output = {
            "status": result.status,
            "category": result.category,
            "reason": result.reason,
            "response": result.response,
        }
    return result


def _finish(response: str, trace: FlowTrace | None) -> str:
    if trace is not None:
        with trace.track("result", "Final response", {}) as event:
            event.output = response
    return response


def _handle_request(
    text: str,
    *,
    conversation_history: Sequence[Mapping[str, str]],
    trace: FlowTrace | None = None,
) -> str:
    attempted_categories = set()
    conversation_context = _format_recent_messages(conversation_history)
    category = _triage(
        text,
        conversation_context,
        trace,
    )

    for attempt in range(MAX_SPECIALIST_ATTEMPTS):
        if category == "emergency":
            return _finish(EMERGENCY_RESPONSE, trace)

        agents = {
            "appointment": scheduling.scheduling_agent,
            "medical_info": medical_info.medical_info_agent,
            "billing": billing.billing_agent,
        }
        agent = agents.get(category)
        if agent is None or category in attempted_categories:
            return _finish(UNROUTED_RESPONSE, trace)

        result = _agent_call(
            category,
            agent,
            text,
            conversation_context,
            trace,
        )
        if result.status == "answered":
            return _finish(result.response, trace)
        if result.category == "emergency":
            return _finish(EMERGENCY_RESPONSE, trace)

        attempted_categories.add(category)
        if attempt + 1 == MAX_SPECIALIST_ATTEMPTS:
            break

        category = _triage(
            text,
            conversation_context,
            trace,
            excluded_categories=attempted_categories,
            suggested_category=result.category,
            handoff_reason=result.reason,
        )

    return _finish(UNROUTED_RESPONSE, trace)
