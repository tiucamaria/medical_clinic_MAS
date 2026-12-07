import unittest
from unittest.mock import patch

from database import appointments


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection
        self.result = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, query, parameters=None):
        self.connection.executed.append((query, parameters))
        if self.connection.results:
            self.result = self.connection.results.pop(0)

    def fetchone(self):
        return self.result

    def fetchall(self):
        return self.result or []


class FakeConnection:
    def __init__(self, results):
        self.results = list(results)
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def cursor(self):
        return FakeCursor(self)


class AppointmentManagementTests(unittest.TestCase):
    def test_cancellation_is_patient_scoped_and_only_for_upcoming_active_slots(self):
        connection = FakeConnection([("appointment-id",)])

        with patch.object(appointments, "get_connection", return_value=connection):
            cancelled = appointments.cancel_appointment(
                "appointment-id",
                "patient-id",
            )

        query, parameters = connection.executed[0]
        self.assertTrue(cancelled)
        self.assertEqual(parameters, ("appointment-id", "patient-id"))
        self.assertIn("patient_id = %s", query)
        self.assertIn("start_at > CURRENT_TIMESTAMP", query)
        self.assertIn("status IN ('scheduled', 'confirmed')", query)

    def test_rescheduling_checks_patient_ownership_and_validates_slot(self):
        connection = FakeConnection([
            ("doctor-id", "service-id"),
            ("appointment-id",),
        ])
        new_start = object()
        new_end = object()

        with (
            patch.object(appointments, "get_connection", return_value=connection),
            patch.object(
                appointments,
                "_get_booking_price_and_validate_slot",
            ) as validate_slot,
        ):
            rescheduled = appointments.reschedule_appointment(
                "appointment-id",
                "patient-id",
                new_start,
                new_end,
            )

        select_query, select_parameters = connection.executed[0]
        update_query, update_parameters = connection.executed[1]
        self.assertTrue(rescheduled)
        self.assertEqual(select_parameters, ("appointment-id", "patient-id"))
        self.assertIn("FOR UPDATE", select_query)
        self.assertIn("patient_id = %s", select_query)
        self.assertEqual(
            update_parameters,
            (new_start, new_end, "appointment-id", "patient-id"),
        )
        self.assertIn("patient_id = %s", update_query)
        validate_slot.assert_called_once_with(
            unittest.mock.ANY,
            "doctor-id",
            "service-id",
            new_start,
            new_end,
        )

    def test_rescheduling_available_slot_search_excludes_current_appointment(self):
        connection = FakeConnection([[]])

        with patch.object(appointments, "get_connection", return_value=connection):
            slots = appointments.get_available_appointment_slots(
                "service-id",
                "2030-01-02",
                "doctor-id",
                "appointment-id",
            )

        query, parameters = connection.executed[0]
        self.assertEqual(slots, [])
        self.assertEqual(
            parameters,
            (
                "service-id",
                "2030-01-02",
                "doctor-id",
                "appointment-id",
            ),
        )
        self.assertIn("exclude_appointment_id", query)


if __name__ == "__main__":
    unittest.main()
