import json
import sys
import unittest
from datetime import date, time
from types import ModuleType
from unittest.mock import patch

rag_stub = ModuleType("agents.memory.rag")
rag_stub.retrieve_context = lambda _query: ""
sys.modules.setdefault("agents.memory.rag", rag_stub)

from agents.scheduling import scheduling_agent  # noqa: E402
from services.appointment_service import (  # noqa: E402
    AppointmentConfirmation,
    AppointmentSlotUnavailable,
    AvailableSlot,
)


class SchedulingAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.slot = AvailableSlot(
            14,
            3,
            "Dr. Ana Ionescu",
            "Cardiologie",
            date(2026, 12, 8),
            time(10, 30),
        )
        self.slots_patch = patch(
            "agents.scheduling.get_available_slots",
            return_value=[self.slot],
        )
        self.slots_patch.start()
        self.addCleanup(self.slots_patch.stop)

    def test_asks_for_missing_booking_details_with_conversation_context(self) -> None:
        response = {
            "action": "ask",
            "response": "What is the patient's full name and phone number?",
            "category": "",
            "reason": "",
            "patient_name": "",
            "phone": "",
            "doctor_name": "",
            "appointment_date": "",
            "appointment_time": "",
        }
        with patch(
            "agents.scheduling.ollama.chat",
            return_value={"message": {"content": json.dumps(response)}},
        ) as chat:
            result = scheduling_agent(
                "I want an appointment.",
                conversation_context="user: I need to see a cardiologist.",
            )

        self.assertEqual(result.response, response["response"])
        prompt = chat.call_args.kwargs["messages"][0]["content"]
        self.assertIn("I need to see a cardiologist.", prompt)
        self.assertIn("Dr. Ana Ionescu", prompt)
        self.assertEqual(
            chat.call_args.kwargs["format"]["properties"]["action"]["enum"],
            ["ask", "book", "handoff"],
        )
        self.assertFalse(chat.call_args.kwargs["think"])

    def test_empty_model_response_is_reported_without_claiming_a_booking(self) -> None:
        with (
            patch(
                "agents.scheduling.ollama.chat",
                return_value={"message": {"content": ""}},
            ),
            patch("agents.scheduling.book_appointment") as book,
        ):
            result = scheduling_agent("I want an appointment.")

        self.assertIn("no appointment was booked", result.response)
        self.assertIn("try again", result.response)
        book.assert_not_called()

    def test_invalid_json_response_is_reported_without_claiming_a_booking(self) -> None:
        with (
            patch(
                "agents.scheduling.ollama.chat",
                return_value={"message": {"content": "not JSON"}},
            ),
            patch("agents.scheduling.book_appointment") as book,
        ):
            result = scheduling_agent("I want an appointment.")

        self.assertIn("no appointment was booked", result.response)
        book.assert_not_called()

    def test_books_only_a_slot_returned_by_the_database(self) -> None:
        response = {
            "action": "book",
            "response": "",
            "category": "",
            "reason": "",
            "patient_name": "Ana Ionescu",
            "phone": "40721234567",
            "doctor_name": "Dr. Ana Ionescu",
            "appointment_date": "2026-12-08",
            "appointment_time": "10:30",
        }
        booking = AppointmentConfirmation(
            22,
            "Ana Ionescu",
            "Dr. Ana Ionescu",
            "Cardiologie",
            self.slot.appointment_date,
            self.slot.start_time,
        )
        with (
            patch(
                "agents.scheduling.ollama.chat",
                return_value={"message": {"content": json.dumps(response)}},
            ),
            patch(
                "agents.scheduling.book_appointment",
                return_value=booking,
            ) as book,
        ):
            result = scheduling_agent("Please book this appointment.")

        book.assert_called_once_with(
            "Ana Ionescu",
            "40721234567",
            "Dr. Ana Ionescu",
            self.slot.appointment_date,
            self.slot.start_time,
        )
        self.assertIn("Your appointment is booked", result.response)
        self.assertIn("Confirmation number: 22", result.response)

    def test_rejects_a_slot_database_reports_unavailable(self) -> None:
        response = {
            "action": "book",
            "response": "",
            "category": "",
            "reason": "",
            "patient_name": "Ana Ionescu",
            "phone": "40721234567",
            "doctor_name": "Dr. Unknown",
            "appointment_date": "2026-12-08",
            "appointment_time": "10:30",
        }
        with (
            patch(
                "agents.scheduling.ollama.chat",
                return_value={"message": {"content": json.dumps(response)}},
            ),
            patch(
                "agents.scheduling.book_appointment",
                side_effect=AppointmentSlotUnavailable,
            ) as book,
            patch(
                "agents.scheduling.get_available_slots",
                side_effect=[[self.slot], [self.slot]],
            ),
        ):
            result = scheduling_agent("Please book this appointment.")

        book.assert_called_once()
        self.assertIn("not available", result.response)


if __name__ == "__main__":
    unittest.main()
