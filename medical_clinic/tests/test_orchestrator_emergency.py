import importlib
import sys
import types
import unittest
from unittest.mock import Mock, patch

from services.emergency_notification import EmergencyNotificationError


def _module(name, **attributes):
    module = types.ModuleType(name)
    for attribute, value in attributes.items():
        setattr(module, attribute, value)
    return module


class EmergencyOrchestrationTests(unittest.TestCase):
    def test_notification_failure_does_not_suppress_emergency_response(self):
        stub_modules = {
            "agents.agent_result": _module(
                "agents.agent_result", unsupported_result=Mock()
            ),
            "agents.billing_agent": _module(
                "agents.billing_agent", billing_agent=Mock()
            ),
            "agents.escalation_agent": _module(
                "agents.escalation_agent", escalation_agent=Mock()
            ),
            "agents.medical_info_agent": _module(
                "agents.medical_info_agent", medical_info_agent=Mock()
            ),
            "agents.scheduling_agent": _module(
                "agents.scheduling_agent", scheduling_agent=Mock()
            ),
            "agents.triage_agent": _module(
                "agents.triage_agent", triage_agent=Mock()
            ),
        }

        with patch.dict(sys.modules, stub_modules):
            orchestrator = importlib.import_module("agents.orchestrator")
            answer = {
                "status": "answered",
                "answer": "Call 112 immediately.",
                "sources": ["emergency_protocol"],
            }
            with (
                patch.object(
                    orchestrator, "triage_agent", return_value="emergency"
                ),
                patch.object(
                    orchestrator,
                    "send_emergency_alert",
                    side_effect=EmergencyNotificationError(
                        "SMTP is not configured"
                    ),
                ),
                patch.object(
                    orchestrator, "escalation_agent", return_value=answer
                ) as escalation,
                patch.object(orchestrator.logger, "exception") as log_failure,
            ):
                result = orchestrator.run_agent_workflow("Emergency")

        self.assertEqual(result, (answer, ["emergency"]))
        escalation.assert_called_once_with("Emergency", "")
        log_failure.assert_called_once()


if __name__ == "__main__":
    unittest.main()
