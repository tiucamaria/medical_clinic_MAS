import json
import unittest
from datetime import date, datetime
from unittest.mock import patch
from uuid import uuid4

import agents.scheduling_agent as scheduling_agent_module


class SchedulingAgentTests(unittest.TestCase):
    def test_searches_slots_when_model_returns_search_with_clarification_status(self):
        doctor_id = str(uuid4())
        service_id = str(uuid4())
        slot = {
            "doctor_id": doctor_id,
            "doctor_first_name": "Ava",
            "doctor_last_name": "Ionescu",
            "service_id": service_id,
            "service_name": "Consultation",
            "duration_minutes": 30,
            "price": 100,
            "currency": "RON",
            "start_at": "2030-01-02T10:00:00",
            "end_at": "2030-01-02T10:30:00",
        }
        model_result = {
            "status": "needs_clarification",
            "answer": "Should I proceed with searching?",
            "sources": [doctor_id, service_id],
            "slot_search": {
                "service_id": service_id,
                "appointment_date": "2030-01-02",
                "doctor_id": doctor_id,
            },
        }

        with (
            patch.object(
                scheduling_agent_module,
                "get_all_doctors",
                return_value=[(doctor_id, "Ava", "Ionescu", None, None, [])],
            ),
            patch.object(
                scheduling_agent_module,
                "get_all_services",
                return_value=[
                    (
                        service_id,
                        "Consultation",
                        "consultation",
                        30,
                        "General",
                        100,
                        "RON",
                        True,
                    )
                ],
            ),
            patch.object(
                scheduling_agent_module.ollama,
                "chat",
                return_value={
                    "message": {"content": json.dumps(model_result)}
                },
            ),
            patch.object(
                scheduling_agent_module,
                "get_available_appointment_slots",
                return_value=[slot],
            ) as search_slots,
        ):
            result = scheduling_agent_module.scheduling_agent(
                "Proceed",
                "Assistant: I can search for available times.",
            )

        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["available_slots"], [slot])
        search_slots.assert_called_once()

    def test_infers_search_for_all_doctors_from_conversation_when_model_omits_it(self):
        doctor_id = str(uuid4())
        service_id = str(uuid4())
        slot = {
            "doctor_id": doctor_id,
            "doctor_first_name": "Ava",
            "doctor_last_name": "Ionescu",
            "service_id": service_id,
            "service_name": "Cardiology Follow-up",
            "duration_minutes": 30,
            "price": 100,
            "currency": "RON",
            "start_at": datetime(2026, 12, 7, 15, 0),
            "end_at": datetime(2026, 12, 7, 15, 30),
        }
        model_result = {
            "status": "answered",
            "answer": (
                "I am searching for available slots for the "
                "Cardiology Follow-up on December 7, 2026, with all doctors."
            ),
            "sources": [],
            "slot_search": None,
        }

        with (
            patch.object(
                scheduling_agent_module,
                "get_all_doctors",
                return_value=[
                    (doctor_id, "Ava", "Ionescu", None, None, [])
                ],
            ),
            patch.object(
                scheduling_agent_module,
                "get_all_services",
                return_value=[
                    (
                        service_id,
                        "Cardiology Follow-up",
                        "consultation",
                        30,
                        "Cardiology",
                        100,
                        "RON",
                        True,
                    )
                ],
            ),
            patch.object(
                scheduling_agent_module.ollama,
                "chat",
                return_value={
                    "message": {"content": json.dumps(model_result)}
                },
            ),
            patch.object(
                scheduling_agent_module,
                "get_available_appointment_slots",
                return_value=[slot],
            ) as search_slots,
        ):
            result = scheduling_agent_module.scheduling_agent(
                "all doctors",
                (
                    "User: Check availability for Cardiology Follow-up on "
                    "December 7, 2026 at 3:00 PM.\n"
                    "Assistant: Would you like me to check all doctors?"
                ),
            )

        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["available_slots"], [slot])
        self.assertEqual(result["requested_time"], "15:00")
        search_slots.assert_called_once_with(
            service_id=service_id,
            appointment_date=date(2026, 12, 7),
            doctor_id=None,
        )


if __name__ == "__main__":
    unittest.main()
