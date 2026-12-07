import sys
import unittest
from datetime import date, time
from types import ModuleType
from unittest.mock import Mock, patch

rag_stub = ModuleType("agents.memory.rag")
rag_stub.retrieve_context = lambda _query: ""
sys.modules.setdefault("agents.memory.rag", rag_stub)

from services.appointment_service import (  # noqa: E402
    AmbiguousAppointment,
    AppointmentNotFound,
    AppointmentConfirmation,
    AppointmentSlotUnavailable,
    AvailableSlot,
    book_appointment,
    cancel_appointment,
    find_appointments_for_cancellation,
    get_available_slots,
)
from flow_trace import FlowTrace  # noqa: E402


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

    def test_records_database_availability_query_in_flow_trace(self) -> None:
        connection = make_connection()
        connection.execute.return_value.fetchall.return_value = []
        trace = FlowTrace("find slots")

        with patch(
            "services.appointment_service.connect_to_database",
            return_value=connection,
        ):
            self.assertEqual(get_available_slots(trace=trace), [])

        tool_events = [event for event in trace.events if event.kind == "tool"]
        self.assertEqual(len(tool_events), 1)
        self.assertEqual(
            tool_events[0].name,
            "PostgreSQL query (available appointment slots)",
        )
        self.assertIn("FROM doctor_schedule", tool_events[0].input)
        self.assertEqual(tool_events[0].status, "completed")

    def test_creates_patient_and_appointment_in_one_transaction(self) -> None:
        connection = make_connection()
        executed_queries = []

        def execute(query, parameters=()):
            executed_queries.append((query, parameters))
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
        self.assertTrue(
            any("INSERT INTO patients" in query for query, _ in executed_queries)
        )
        self.assertTrue(
            any("INSERT INTO appointments" in query for query, _ in executed_queries)
        )
        appointment_insert = next(
            (query, parameters)
            for query, parameters in executed_queries
            if "INSERT INTO appointments" in query
        )
        self.assertIn("hour", appointment_insert[0])
        self.assertEqual(
            appointment_insert[1],
            (7, 3, 14, requested_date, time(10, 30)),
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

    def test_finds_cancellation_match_without_appointment_id(self) -> None:
        row = (
            22,
            "Ana Ionescu",
            "Dr. Ana Ionescu",
            "Cardiologie",
            date(2026, 12, 8),
            time(10, 30),
        )
        connection = make_connection()
        connection.execute.return_value.fetchall.return_value = [row]

        with patch(
            "services.appointment_service.connect_to_database",
            return_value=connection,
        ):
            matches = find_appointments_for_cancellation(
                "Ana Ionescu",
                date(2026, 12, 8),
                time(10, 30),
                "Cardiologie",
            )

        self.assertEqual(matches, [AppointmentConfirmation(*row)])
        query, parameters = connection.execute.call_args.args
        self.assertIn("lower(patient.full_name) = lower(%s)", query)
        self.assertIn("lower(doctor.specialization) = lower(%s)", query)
        self.assertEqual(
            parameters,
            ("Ana Ionescu", date(2026, 12, 8), time(10, 30), "Cardiologie", "", ""),
        )
        self.assertNotIn("appointment.id_appointment = %s", query)

    def test_cancellation_deletes_appointment_row_only(self) -> None:
        row = (
            22,
            "Ana Ionescu",
            "Dr. Ana Ionescu",
            "Cardiologie",
            date(2026, 12, 8),
            time(10, 30),
            14,
            7,
        )
        connection = make_connection()

        def execute(query, _parameters=()):
            cursor = Mock()
            if "FOR UPDATE OF appointment, patient" in query:
                cursor.fetchall.return_value = [row]
            elif "DELETE FROM appointments" in query:
                cursor.fetchone.return_value = (22,)
            return cursor

        connection.execute.side_effect = execute

        with patch(
            "services.appointment_service.connect_to_database",
            return_value=connection,
        ):
            result = cancel_appointment(
                "Ana Ionescu",
                date(2026, 12, 8),
                time(10, 30),
                "Cardiologie",
            )

        self.assertEqual(result, AppointmentConfirmation(*row[:6]))
        queries = [call.args[0] for call in connection.execute.call_args_list]
        self.assertIn("DELETE FROM appointments", queries[-1])
        self.assertNotIn("DELETE FROM patients", "\n".join(queries))
        self.assertEqual(connection.execute.call_args_list[-1].args[1], (22, 7))

    def test_ambiguous_cancellation_does_not_delete_any_appointment(self) -> None:
        rows = [
            (
                22,
                "Ana Ionescu",
                "Dr. Ana Ionescu",
                "Cardiologie",
                date(2026, 12, 8),
                time(10, 30),
                14,
                7,
            ),
            (
                23,
                "Ana Ionescu",
                "Dr. Mihai Popescu",
                "Cardiologie",
                date(2026, 12, 8),
                time(10, 30),
                18,
                7,
            ),
        ]
        connection = make_connection()
        connection.execute.return_value.fetchall.return_value = rows

        with patch(
            "services.appointment_service.connect_to_database",
            return_value=connection,
        ):
            with self.assertRaises(AmbiguousAppointment):
                cancel_appointment(
                    "Ana Ionescu",
                    date(2026, 12, 8),
                    time(10, 30),
                    "Cardiologie",
                )

        self.assertEqual(connection.execute.call_count, 1)

    def test_missing_cancellation_match_is_not_deleted(self) -> None:
        connection = make_connection()
        connection.execute.return_value.fetchall.return_value = []

        with patch(
            "services.appointment_service.connect_to_database",
            return_value=connection,
        ):
            with self.assertRaises(AppointmentNotFound):
                cancel_appointment(
                    "Ana Ionescu",
                    date(2026, 12, 8),
                    time(10, 30),
                    "Cardiologie",
                )

        self.assertEqual(connection.execute.call_count, 1)


if __name__ == "__main__":
    unittest.main()
