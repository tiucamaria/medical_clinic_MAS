import sys
import unittest
from types import ModuleType
from unittest.mock import patch

rag_stub = ModuleType("agents.memory.rag")
rag_stub.retrieve_context = lambda _query: ""
sys.modules.setdefault("agents.memory.rag", rag_stub)

from agents import medical_info  # noqa: E402
from agents.orchestrator import (  # noqa: E402
    EMERGENCY_RESPONSE,
    UNROUTED_RESPONSE,
    handle_request,
)
from agents.result import (  # noqa: E402
    AGENT_RESULT_SCHEMA,
    AgentResult,
    InvalidAgentResponse,
    parse_agent_result,
)


class RequestOrchestratorTests(unittest.TestCase):
    def test_handoff_retries_once_with_triage_feedback(self) -> None:
        handoff = AgentResult(
            status="handoff",
            category="billing",
            reason="The user is asking for a price.",
        )
        answer = AgentResult(status="answered", response="The price is 100 RON.")
        with (
            patch(
                "agents.triage.triage_agent",
                side_effect=["medical_info", "billing"],
            ) as triage,
            patch(
                "agents.medical_info.medical_info_agent",
                return_value=handoff,
            ),
            patch("agents.billing.billing_agent", return_value=answer),
        ):
            response = handle_request("How much does the scan cost?")

        self.assertEqual(response, "The price is 100 RON.")
        self.assertEqual(triage.call_count, 2)
        self.assertEqual(
            triage.call_args_list[1].kwargs["excluded_categories"],
            {"medical_info"},
        )
        self.assertEqual(
            triage.call_args_list[1].kwargs["suggested_category"],
            "billing",
        )

    def test_emergency_triage_bypasses_specialist_agents(self) -> None:
        with (
            patch("agents.triage.triage_agent", return_value="emergency"),
            patch("agents.medical_info.medical_info_agent") as medical_info,
            patch("agents.billing.billing_agent") as billing,
            patch("agents.scheduling.scheduling_agent") as scheduling,
        ):
            response = handle_request("I may be having an emergency.")

        self.assertEqual(response, EMERGENCY_RESPONSE)
        medical_info.assert_not_called()
        billing.assert_not_called()
        scheduling.assert_not_called()

    def test_second_handoff_stops_without_a_third_agent_attempt(self) -> None:
        handoff = AgentResult(
            status="handoff",
            category="appointment",
            reason="This request is outside my scope.",
        )
        with (
            patch(
                "agents.triage.triage_agent",
                side_effect=["medical_info", "billing"],
            ) as triage,
            patch(
                "agents.medical_info.medical_info_agent",
                return_value=handoff,
            ),
            patch("agents.billing.billing_agent", return_value=handoff),
        ):
            response = handle_request("Please help with this request.")

        self.assertEqual(response, UNROUTED_RESPONSE)
        self.assertEqual(triage.call_count, 2)

    def test_agent_errors_are_not_retried_as_handoffs(self) -> None:
        with (
            patch("agents.triage.triage_agent", return_value="billing"),
            patch(
                "agents.billing.billing_agent",
                side_effect=RuntimeError("database unavailable"),
            ) as billing,
        ):
            with self.assertRaisesRegex(RuntimeError, "database unavailable"):
                handle_request("How much does a consultation cost?")

        billing.assert_called_once()

    def test_only_the_last_ten_messages_are_passed_as_context(self) -> None:
        history = [
            {"role": "user", "content": f"message {index}"}
            for index in range(12)
        ]
        with (
            patch("agents.triage.triage_agent", return_value="billing") as triage,
            patch(
                "agents.billing.billing_agent",
                return_value=AgentResult(status="answered", response="Done."),
            ),
        ):
            self.assertEqual(
                handle_request("current request", conversation_history=history),
                "Done.",
            )

        context = triage.call_args.kwargs["conversation_context"]
        self.assertNotIn("message 1\n", context)
        self.assertIn("message 2", context)
        self.assertIn("message 11", context)

    def test_scheduling_agent_receives_recent_conversation_context(self) -> None:
        history = [
            {"role": "assistant", "content": "Which date works for you?"},
            {"role": "user", "content": "Tuesday morning."},
        ]
        with (
            patch("agents.triage.triage_agent", return_value="appointment"),
            patch(
                "agents.scheduling.scheduling_agent",
                return_value=AgentResult(
                    status="answered",
                    response="Please provide your full name.",
                ),
            ) as scheduling,
        ):
            response = handle_request(
                "Tuesday morning.",
                conversation_history=history,
            )

        self.assertEqual(response, "Please provide your full name.")
        self.assertIn(
            "assistant: Which date works for you?",
            scheduling.call_args.kwargs["conversation_context"],
        )

    def test_medical_info_agent_can_handoff_when_retrieval_is_empty(self) -> None:
        handoff = (
            '{"status":"handoff","category":"billing",'
            '"reason":"The question asks for a price.","response":""}'
        )
        with (
            patch("agents.medical_info.retrieve_context", return_value=""),
            patch(
                "agents.medical_info.ollama.chat",
                return_value={"message": {"content": handoff}},
            ) as chat,
        ):
            result = medical_info.medical_info_agent("How much does this cost?")

        self.assertEqual(result.status, "handoff")
        self.assertEqual(result.category, "billing")
        self.assertEqual(chat.call_args.kwargs["format"], AGENT_RESULT_SCHEMA)
        prompt = chat.call_args.kwargs["messages"][0]["content"]
        self.assertIn("including when no context was retrieved", prompt)

    def test_agent_result_rejects_an_invalid_status(self) -> None:
        with self.assertRaisesRegex(InvalidAgentResponse, "invalid status"):
            parse_agent_result(
                '{"status":"answer","response":"Try again.","category":"","reason":""}'
            )

    def test_agent_result_rejects_a_handoff_without_a_reason(self) -> None:
        with self.assertRaisesRegex(InvalidAgentResponse, "must include a reason"):
            parse_agent_result(
                '{"status":"handoff","response":"","category":"billing","reason":""}'
            )


if __name__ == "__main__":
    unittest.main()
