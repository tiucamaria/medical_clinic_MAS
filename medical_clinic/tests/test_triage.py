import sys
import unittest
from types import ModuleType
from unittest.mock import patch

rag_stub = ModuleType("agents.memory.rag")
rag_stub.retrieve_context = lambda _query: ""
sys.modules.setdefault("agents.memory.rag", rag_stub)

from agents.triage import triage_agent  # noqa: E402


class TriageRetryTests(unittest.TestCase):
    def test_retriage_excludes_attempted_category_and_considers_feedback(self) -> None:
        with patch(
            "agents.triage.ollama.chat",
            return_value={"message": {"content": "appointment"}},
        ) as chat:
            category = triage_agent(
                "Can I book an appointment?",
                excluded_categories={"medical_info"},
                suggested_category="appointment",
                handoff_reason="This request concerns booking.",
            )

        self.assertEqual(category, "appointment")
        prompt = chat.call_args.kwargs["messages"][0]["content"]
        available_categories = next(
            line.strip()
            for line in prompt.splitlines()
            if line.strip().startswith("appointment,")
        )
        self.assertEqual(available_categories, "appointment, billing, emergency")
        self.assertIn("This request concerns booking.", prompt)

    def test_billing_heuristic_does_not_restore_an_excluded_route(self) -> None:
        with patch(
            "agents.triage.ollama.chat",
            return_value={"message": {"content": "medical_info"}},
        ) as chat:
            category = triage_agent(
                "How much does a consultation cost?",
                excluded_categories={"billing"},
            )

        self.assertEqual(category, "medical_info")
        prompt = chat.call_args.kwargs["messages"][0]["content"]
        available_categories = next(
            line.strip()
            for line in prompt.splitlines()
            if line.strip().startswith("appointment,")
        )
        self.assertEqual(available_categories, "appointment, medical_info, emergency")

    def test_explicit_cancellation_routes_to_appointments(self) -> None:
        with patch(
            "agents.triage.ollama.chat",
            return_value={"message": {"content": "medical_info"}},
        ):
            category = triage_agent("Please cancel my appointment.")

        self.assertEqual(category, "appointment")

    def test_cancellation_heuristic_does_not_override_emergency_triage(self) -> None:
        with patch(
            "agents.triage.ollama.chat",
            return_value={"message": {"content": "emergency"}},
        ):
            category = triage_agent(
                "I need to cancel, and I am having severe chest pain."
            )

        self.assertEqual(category, "emergency")


if __name__ == "__main__":
    unittest.main()
