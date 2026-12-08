import json
import sys
import unittest
from datetime import date, time
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

rag_stub = ModuleType("agents.memory.rag")
rag_stub.retrieve_context = lambda _query: ""
sys.modules.setdefault("agents.memory.rag", rag_stub)

from agents.single_agent import (  # noqa: E402
    EMERGENCY_RESPONSE,
    handle_single_agent_request,
)
from services.appointment_service import (  # noqa: E402
    AppointmentConfirmation,
    AvailableSlot,
)
from services.procedure_price_service import ProcedurePrice  # noqa: E402


def model_result(action: str, **fields: str) -> dict:
    result = {
        "action": action,
        "response": "",
        "patient_name": "",
        "phone": "",
        "doctor_name": "",
        "appointment_date": "",
        "appointment_time": "",
        "specialization": "",
    }
    result.update(fields)
    return {"message": {"content": json.dumps(result)}}


class SingleAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.slot = AvailableSlot(
            14,
            3,
            "Dr. Ana Ionescu",
            "Cardiologie",
            date(2026, 12, 8),
            time(10, 30),
        )

    def test_one_model_handles_the_request_with_all_service_context(self) -> None:
        prices = [ProcedurePrice("Cardiologie", "ECG", 120, "RON")]
        with (
            patch(
                "agents.single_agent.retrieve_context",
                return_value="Blood tests require fasting.",
            ) as retrieve,
            patch(
                "agents.single_agent.get_procedure_prices",
                return_value=prices,
            ) as get_prices,
            patch(
                "agents.single_agent.get_available_slots",
                return_value=[self.slot],
            ) as get_slots,
            patch(
                "agents.single_agent.ollama.chat",
                return_value=model_result(
                    "answer",
                    response="The clinic knowledge base says to fast.",
                ),
            ) as chat,
        ):
            response = handle_single_agent_request(
                "Should I fast before a blood test?",
                conversation_history=[
                    {"role": "user", "content": "Previous question"},
                ],
            )

        self.assertEqual(
            response,
            "The clinic knowledge base says to fast.",
        )
        retrieve.assert_called_once()
        get_prices.assert_called_once_with()
        get_slots.assert_called_once_with()
        chat.assert_called_once()
        prompt = chat.call_args.kwargs["messages"][0]["content"]
        self.assertIn("Blood tests require fasting.", prompt)
        self.assertIn("ECG (Cardiologie): 120.00 RON", prompt)
        self.assertIn("Dr. Ana Ionescu (Cardiologie)", prompt)

    def test_booking_is_confirmed_only_after_service_success(self) -> None:
        booking = AppointmentConfirmation(
            22,
            "Ana Ionescu",
            "Dr. Ana Ionescu",
            "Cardiologie",
            self.slot.appointment_date,
            self.slot.start_time,
        )
        with (
            patch("agents.single_agent.retrieve_context", return_value=""),
            patch("agents.single_agent.get_procedure_prices", return_value=[]),
            patch(
                "agents.single_agent.get_available_slots",
                return_value=[self.slot],
            ),
            patch(
                "agents.single_agent.ollama.chat",
                return_value=model_result(
                    "book",
                    patient_name="Ana Ionescu",
                    phone="40721234567",
                    doctor_name="Dr. Ana Ionescu",
                    appointment_date="2026-12-08",
                    appointment_time="10:30",
                ),
            ) as chat,
            patch(
                "agents.single_agent.book_appointment",
                return_value=booking,
            ) as book,
        ):
            response = handle_single_agent_request("Book the cardiology slot.")

        chat.assert_called_once()
        book.assert_called_once_with(
            "Ana Ionescu",
            "40721234567",
            "Dr. Ana Ionescu",
            self.slot.appointment_date,
            self.slot.start_time,
        )
        self.assertIn("Your appointment is booked", response)
        self.assertIn("Confirmation number: 22", response)

    def test_cancellation_requires_confirmation_and_skips_second_model_call(self) -> None:
        appointment = AppointmentConfirmation(
            22,
            "Ana Ionescu",
            "Dr. Ana Ionescu",
            "Cardiologie",
            self.slot.appointment_date,
            self.slot.start_time,
        )
        with (
            patch("agents.single_agent.retrieve_context", return_value=""),
            patch("agents.single_agent.get_procedure_prices", return_value=[]),
            patch(
                "agents.single_agent.get_available_slots",
                return_value=[self.slot],
            ),
            patch(
                "agents.single_agent.ollama.chat",
                return_value=model_result(
                    "cancel",
                    patient_name="Ana Ionescu",
                    appointment_date="2026-12-08",
                    appointment_time="10:30",
                    specialization="Cardiologie",
                ),
            ),
            patch(
                "agents.single_agent.find_appointments_for_cancellation",
                return_value=[appointment],
            ),
        ):
            confirmation = handle_single_agent_request("Cancel my appointment.")

        self.assertIn("Reply exactly: YES, CANCEL", confirmation)
        history = [
            {"role": "assistant", "content": confirmation},
            {"role": "user", "content": "YES, CANCEL"},
        ]
        with (
            patch("agents.single_agent.ollama.chat") as chat,
            patch(
                "agents.single_agent.cancel_appointment",
                return_value=appointment,
            ) as cancel,
        ):
            response = handle_single_agent_request(
                "YES, CANCEL",
                conversation_history=history,
            )

        chat.assert_not_called()
        cancel.assert_called_once_with(
            "Ana Ionescu",
            self.slot.appointment_date,
            self.slot.start_time,
            "Cardiologie",
            "Dr. Ana Ionescu",
        )
        self.assertIn("has been cancelled", response)

    def test_emergency_action_returns_fixed_guidance(self) -> None:
        with (
            patch("agents.single_agent.retrieve_context", return_value=""),
            patch("agents.single_agent.get_procedure_prices", return_value=[]),
            patch("agents.single_agent.get_available_slots", return_value=[]),
            patch(
                "agents.single_agent.ollama.chat",
                return_value=model_result("emergency"),
            ) as chat,
        ):
            response = handle_single_agent_request("This may be an emergency.")

        chat.assert_called_once()
        self.assertEqual(response, EMERGENCY_RESPONSE)

    def test_single_agent_app_runs_as_a_separate_streamlit_app(self) -> None:
        app_path = Path(__file__).resolve().parents[1] / "single_agent_app.py"
        with (
            patch("database.connection.check_database_connection"),
            patch(
                "agents.single_agent.handle_single_agent_request",
                return_value="Single-agent answer.",
            ),
        ):
            app = AppTest.from_file(str(app_path)).run()
            app.chat_input[0].set_value("Hello").run()

        self.assertFalse(app.exception)
        self.assertIn(
            "Single-agent answer.",
            " ".join(message.value for message in app.markdown),
        )


if __name__ == "__main__":
    unittest.main()
