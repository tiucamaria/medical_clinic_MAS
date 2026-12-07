import sys
import unittest
from datetime import date, time
from types import ModuleType
from unittest.mock import Mock, patch

rag_stub = ModuleType("agents.memory.rag")
rag_stub.retrieve_context = lambda _query: ""
sys.modules.setdefault("agents.memory.rag", rag_stub)

from services.appointment_service import (  # noqa: E402
    AppointmentConfirmation,
    AppointmentSlotUnavailable,
    AvailableSlot,
    book_appointment,
    get_available_slots,
)


def make_connection():
    connection = Mock()
    connection.__enter__ = Mock(return_value=connection)
    connection.__exit__ = Mock(return_value=False)
    return connection


class AppointmentServiceTests(unittest.TestCase):
    def test_reads_database_availability_as_slots(self) -> None:
        rows = [
            (
                14,
                3,
                "Dr. Ana Ionescu",
                "Cardiologie",
                date(2026, 12, 8),
                time(10, 30),
            )
        ]
        connection = make_connection()
        connection.execute.return_value.fetchall.return_value = rows

        with patch(
            "services.appointment_service.connect_to_database",
            return_value=connection,
        ):
            result = get_available_slots(days_ahead=10, limit=20)

        self.assertEqual(result, [AvailableSlot(*rows[0])])
        self.assertIn("FROM doctor_schedule", connection.execute.call_args.args[0])
        self.assertIn("NOT EXISTS", connection.execute.call_args.args[0])
        self.assertEqual(connection.execute.call_args.args[1], (10, 20))

    def test_creates_patient_and_appointment_in_one_transaction(self) -> None:
        connection = make_connection()
        executed_queries = []

        def execute(query, parameters=()):
            executed_queries.append(query)
            cursor = Mock()
            if "FROM patients" in query:
                cursor.fetchone.return_value = None
            elif "WHERE lower(doctor.full_name) = lower(%s)" in query:
                cursor.fetchone.return_value = (
                    14,
                    3,
                    "Dr. Ana Ionescu",
                    "Cardiologie",
                    time(10, 30),
                )
            elif "WHERE schedule.id_schedule = %s" in query:
                cursor.fetchone.return_value = (
                    3,
                    "Dr. Ana Ionescu",
                    "Cardiologie",
                    time(10, 30),
                )
            elif "INSERT INTO patients" in query:
                cursor.fetchone.return_value = (7,)
            elif "INSERT INTO appointments" in query:
                cursor.fetchone.return_value = (22,)
            return cursor

        connection.execute.side_effect = execute
        requested_date = date(2026, 12, 8)

        with patch(
            "services.appointment_service.connect_to_database",
            return_value=connection,
        ):
            result = book_appointment(
                "  Ana   Ionescu ",
                "+40 (721) 234-567",
                "Dr. Ana Ionescu",
                requested_date,
                time(10, 30),
            )

        self.assertEqual(
            result,
            AppointmentConfirmation(
                22,
                "Ana Ionescu",
                "Dr. Ana Ionescu",
                "Cardiologie",
                requested_date,
                time(10, 30),
            ),
        )
        self.assertTrue(any("INSERT INTO patients" in query for query in executed_queries))
        self.assertTrue(
            any("INSERT INTO appointments" in query for query in executed_queries)
        )

    def test_existing_booking_is_returned_without_duplicate_inserts(self) -> None:
        connection = make_connection()
        requested_date = date(2026, 12, 8)

        def execute(query, _parameters=()):
            cursor = Mock()
            if "FROM patients" in query:
                cursor.fetchone.return_value = (7,)
            elif "WHERE lower(doctor.full_name) = lower(%s)" in query:
                cursor.fetchone.return_value = (
                    14,
                    3,
                    "Dr. Ana Ionescu",
                    "Cardiologie",
                    time(10, 30),
                )
            elif "SELECT\n                        appointment.id_appointment" in query:
                cursor.fetchone.return_value = (
                    22,
                    "Ana Ionescu",
                    "Dr. Ana Ionescu",
                    "Cardiologie",
                    requested_date,
                    time(10, 30),
                )
            return cursor

        connection.execute.side_effect = execute

        with patch(
            "services.appointment_service.connect_to_database",
            return_value=connection,
        ):
            result = book_appointment(
                "Ana Ionescu",
                "40721234567",
                "Dr. Ana Ionescu",
                requested_date,
                time(10, 30),
            )

        self.assertEqual(result.appointment_id, 22)
        self.assertFalse(
            any(
                "INSERT INTO appointments" in call.args[0]
                for call in connection.execute.call_args_list
            )
        )

    def test_existing_patient_is_reused_for_a_new_appointment(self) -> None:
        connection = make_connection()
        requested_date = date(2026, 12, 8)

        def execute(query, _parameters=()):
            cursor = Mock()
            if "WHERE lower(doctor.full_name) = lower(%s)" in query:
                cursor.fetchone.return_value = (
                    14,
                    3,
                    "Dr. Ana Ionescu",
                    "Cardiologie",
                    time(10, 30),
                )
            elif "FROM patients" in query:
                cursor.fetchone.return_value = (7,)
            elif "SELECT\n                        appointment.id_appointment" in query:
                cursor.fetchone.return_value = None
            elif "WHERE schedule.id_schedule = %s" in query:
                cursor.fetchone.return_value = (
                    3,
                    "Dr. Ana Ionescu",
                    "Cardiologie",
                    time(10, 30),
                )
            elif "INSERT INTO appointments" in query:
                cursor.fetchone.return_value = (22,)
            return cursor

        connection.execute.side_effect = execute

        with patch(
            "services.appointment_service.connect_to_database",
            return_value=connection,
        ):
            result = book_appointment(
                "Ana Ionescu",
                "40721234567",
                "Dr. Ana Ionescu",
                requested_date,
                time(10, 30),
            )

        self.assertEqual(result.appointment_id, 22)
        self.assertFalse(
            any(
                "INSERT INTO patients" in call.args[0]
                for call in connection.execute.call_args_list
            )
        )

    def test_unavailable_slot_does_not_create_patient(self) -> None:
        connection = make_connection()

        def execute(query, _parameters=()):
            cursor = Mock()
            if "WHERE lower(doctor.full_name) = lower(%s)" in query:
                cursor.fetchone.return_value = None
            elif "FROM patients" in query:
                cursor.fetchone.return_value = None
            elif "WHERE schedule.id_schedule = %s" in query:
                cursor.fetchone.return_value = None
            return cursor

        connection.execute.side_effect = execute

        with patch(
            "services.appointment_service.connect_to_database",
            return_value=connection,
        ):
            with self.assertRaises(AppointmentSlotUnavailable):
                book_appointment(
                    "Ana Ionescu",
                    "40721234567",
                    "Dr. Ana Ionescu",
                    date(2026, 12, 8),
                    time(10, 30),
                )

        self.assertFalse(
            any(
                "INSERT INTO patients" in call.args[0]
                for call in connection.execute.call_args_list
            )
        )


if __name__ == "__main__":
    unittest.main()
