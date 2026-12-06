import json


AGENT_RESULT_FORMAT = {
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
    },
    "required": ["status", "answer", "sources"],
    "additionalProperties": False,
}


def unsupported_result(message):
    return {
        "status": "unsupported",
        "answer": message,
        "sources": [],
    }


def parse_agent_result(content, allowed_sources):
    try:
        result = json.loads(content)
    except (TypeError, json.JSONDecodeError):
        return unsupported_result("The agent did not return a valid result.")

    if not isinstance(result, dict):
        return unsupported_result("The agent returned an invalid result.")

    status = result.get("status")
    answer = result.get("answer")
    sources = result.get("sources")

    if (
        not isinstance(status, str)
        or status not in {
            "answered",
            "unsupported",
            "needs_clarification",
        }
        or not isinstance(answer, str)
        or not isinstance(sources, list)
        or not all(isinstance(source, str) for source in sources)
    ):
        return unsupported_result("The agent returned an invalid result.")

    verified_sources = list(dict.fromkeys(
        source for source in sources if source in allowed_sources
    ))

    if status == "answered" and not verified_sources:
        return unsupported_result(
            "The agent did not provide a verifiable data source."
        )

    if status == "needs_clarification" and not answer.strip():
        return unsupported_result(
            "The agent did not provide a clarification question."
        )

    return {
        "status": status,
        "answer": answer,
        "sources": verified_sources,
    }
