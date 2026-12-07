import sys
import unittest
from types import ModuleType
from unittest.mock import patch

rag_stub = ModuleType("agents.memory.rag")
rag_stub.retrieve_context = lambda _query: ""
sys.modules.setdefault("agents.memory.rag", rag_stub)

from agents.orchestrator import handle_request  # noqa: E402
from agents.result import AgentResult  # noqa: E402
from flow_trace import FlowTrace, traced_call  # noqa: E402


class FlowTraceTests(unittest.TestCase):
    def test_records_successful_operation_input_and_output(self) -> None:
        trace = FlowTrace("request")

        result = traced_call(
            trace,
            "test tool",
            {"query": "example"},
            lambda: {"answer": "found"},
        )

        self.assertEqual(result, {"answer": "found"})
        event = trace.events[-1]
        self.assertEqual(event.kind, "tool")
        self.assertEqual(event.status, "completed")
        self.assertIn('"query": "example"', event.input)
        self.assertIn('"answer": "found"', event.output)

    def test_records_failed_operation_and_propagates_error(self) -> None:
        trace = FlowTrace("request")

        def fail():
            raise RuntimeError("tool failed")

        with self.assertRaisesRegex(RuntimeError, "tool failed"):
            traced_call(
                trace,
                "failing tool",
                {},
                fail,
            )

        self.assertEqual(trace.events[-1].status, "failed")
        self.assertEqual(trace.events[-1].error, "RuntimeError: tool failed")

    def test_orchestrator_records_triage_agent_and_final_response(self) -> None:
        trace = FlowTrace("question")
        with (
            patch("agents.triage.triage_agent", return_value="billing"),
            patch(
                "agents.billing.billing_agent",
                return_value=AgentResult(status="answered", response="Answer."),
            ),
        ):
            response = handle_request("question", trace=trace)

        self.assertEqual(response, "Answer.")
        self.assertEqual(
            [event.name for event in trace.events],
            [
                "User input",
                "Request orchestration",
                "Triage",
                "billing agent",
                "Final response",
            ],
        )
        self.assertTrue(all(event.status == "completed" for event in trace.events))


if __name__ == "__main__":
    unittest.main()
