import sys
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

rag_stub = ModuleType("agents.memory.rag")
rag_stub.retrieve_context = Mock(return_value="")
sys.modules.setdefault("agents.memory.rag", rag_stub)


class AppRoutingTests(unittest.TestCase):
    def test_emergency_category_returns_fixed_safety_message(self) -> None:
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        with patch("database.connection.check_database_connection"), patch(
            "agents.triage.triage_agent", return_value="emergency"
        ):
            app = AppTest.from_file(str(app_path)).run()
            app.chat_input[0].set_value("I may be having an emergency").run()

        response = " ".join(message.value for message in app.markdown)
        self.assertIn("Contact local emergency services immediately", response)
        self.assertFalse(app.exception)
        traces = app.session_state["flow_traces"]
        self.assertEqual(len(traces), 1)
        self.assertTrue(
            any(event.name == "Final response" for event in traces[0].trace.events)
        )


if __name__ == "__main__":
    unittest.main()
