import re
from datetime import date, time
from typing import NamedTuple

import psycopg

from database.connection import connect_to_database
from flow_trace import FlowTrace, traced_call


class AvailableSlot(NamedTuple):
    schedule_id: int
    doctor_id: int
    doctor_name: str
    specialization: str
    appointment_date: date
    start_time: time


class AppointmentConfirmation(NamedTuple):
    appointment_id: int
    patient_name: str
    doctor_name: str
    specialization: str
    appointment_date: date
    start_time: time


class AppointmentSlotUnavailable(Exception):
    pass


class AppointmentNotFound(Exception):
    pass


class AmbiguousAppointment(Exception):
    def __init__(self, appointments: list[AppointmentConfirmation]) -> None:
        self.appointments = appointments
        super().__init__("More than one appointment matches those details.")


class InvalidAppointmentDetails(Exception):
    pass


def _execute(
    connection,
    name: str,
    statement: str,
    parameters=(),
    *,
    trace: FlowTrace | None = None,
    fetch: str = "none",
):
    def operation():
        cursor = connection.execute(statement, parameters)
        if fetch == "one":
            return cursor.fetchone()
        if fetch == "all":
            return cursor.fetchall()
        return {"rowcount": cursor.rowcount}

    return traced_call(
        trace,
        name,
        {"sql": statement.strip(), "parameters": parameters},
        operation,
    )


_CANCELLATION_MATCH_QUERY = """
SELECT
    appointment.id_appointment,
    patient.full_name,
    doctor.full_name,
    doctor.specialization,
    appointment.appointment_date,
    appointment.hour,
    schedule.id_schedule,
    appointment.id_patient
FROM appointments AS appointment
JOIN patients AS patient
  ON patient.id_patient = appointment.id_patient
JOIN doctors AS doctor
  ON doctor.id_doctor = appointment.id_doctor
JOIN doctor_schedule AS schedule
  ON schedule.id_schedule = appointment.id_schedule
WHERE lower(patient.full_name) = lower(%s)
  AND appointment.appointment_date = %s
  AND appointment.hour = %s
  AND lower(doctor.specialization) = lower(%s)
  AND (%s = '' OR lower(doctor.full_name) = lower(%s))
  AND appointment.appointment_date >= CURRENT_DATE
  AND (
      appointment.appointment_date > CURRENT_DATE
      OR appointment.hour > LOCALTIME
  )
ORDER BY appointment.id_appointment
LIMIT 2
"""

_AVAILABLE_SLOTS_QUERY = """
WITH ranked_slots AS (
    SELECT
        schedule.id_schedule,
        doctor.id_doctor,
        doctor.full_name,
        doctor.specialization,
        calendar.appointment_date::date AS appointment_date,
        schedule.start_time,
        ROW_NUMBER() OVER (
            PARTITION BY calendar.appointment_date::date, doctor.id_doctor
            ORDER BY schedule.start_time
        ) AS doctor_day_slot_rank
    FROM doctor_schedule AS schedule
    JOIN doctors AS doctor
      ON doctor.id_doctor = schedule.id_doctor
    CROSS JOIN LATERAL generate_series(
        CURRENT_DATE::timestamp,
        (CURRENT_DATE + %s)::timestamp,
        INTERVAL '1 day'
    ) AS calendar(appointment_date)
    WHERE schedule.day_of_week =
          EXTRACT(ISODOW FROM calendar.appointment_date)::INTEGER
      AND (
          calendar.appointment_date::date > CURRENT_DATE
          OR schedule.start_time > LOCALTIME
      )
      AND NOT EXISTS (
          SELECT 1
          FROM appointments AS appointment
          WHERE appointment.id_schedule = schedule.id_schedule
            AND appointment.appointment_date =
                calendar.appointment_date::date
      )
)
SELECT
    id_schedule,
    id_doctor,
    full_name,
    specialization,
    appointment_date,
    start_time
FROM ranked_slots
WHERE doctor_day_slot_rank <= 2
ORDER BY appointment_date, start_time, full_name
LIMIT %s
"""

_AVAILABLE_SLOT_QUERY = """
SELECT
    doctor.id_doctor,
    doctor.full_name,
    doctor.specialization,
    schedule.start_time
FROM doctor_schedule AS schedule
JOIN doctors AS doctor
  ON doctor.id_doctor = schedule.id_doctor
WHERE schedule.id_schedule = %s
  AND schedule.day_of_week = EXTRACT(ISODOW FROM %s::date)::INTEGER
  AND %s::date >= CURRENT_DATE
  AND (%s::date > CURRENT_DATE OR schedule.start_time > LOCALTIME)
  AND NOT EXISTS (
      SELECT 1
      FROM appointments AS appointment
      WHERE appointment.id_schedule = schedule.id_schedule
        AND appointment.appointment_date = %s::date
  )
"""

_SCHEDULE_BY_PREFERENCE_QUERY = """
SELECT
    schedule.id_schedule,
    doctor.id_doctor,
    doctor.full_name,
    doctor.specialization,
    schedule.start_time
FROM doctor_schedule AS schedule
JOIN doctors AS doctor
  ON doctor.id_doctor = schedule.id_doctor
WHERE lower(doctor.full_name) = lower(%s)
  AND schedule.start_time = %s
  AND schedule.day_of_week = EXTRACT(ISODOW FROM %s::date)::INTEGER
  AND %s::date >= CURRENT_DATE
  AND (%s::date > CURRENT_DATE OR schedule.start_time > LOCALTIME)
"""


def get_available_slots(
    days_ahead: int = 30,
    limit: int = 100,
    *,
    trace: FlowTrace | None = None,
) -> list[AvailableSlot]:
    if days_ahead < 0:
        raise ValueError("days_ahead must not be negative.")
    if limit < 1:
        raise ValueError("limit must be positive.")

    with connect_to_database() as connection:
        rows = _execute(
            connection,
            "PostgreSQL query (available appointment slots)",
            _AVAILABLE_SLOTS_QUERY,
            (days_ahead, limit),
            trace=trace,
            fetch="all",
        )
    return [AvailableSlot(*row) for row in rows]


def _validate_cancellation_details(
    patient_name: str,
    appointment_date: date,
    appointment_time: time,
    specialization: str,
    doctor_name: str,
) -> tuple[str, str, str]:
    if not isinstance(patient_name, str):
        raise InvalidAppointmentDetails("Please provide the patient's full name.")
    patient_name = " ".join(patient_name.split())
    if not patient_name or len(patient_name) > 150:
        raise InvalidAppointmentDetails("Please provide the patient's full name.")
    if not isinstance(appointment_date, date):
        raise InvalidAppointmentDetails("Please provide the appointment date.")
    if not isinstance(appointment_time, time) or appointment_time.tzinfo is not None:
        raise InvalidAppointmentDetails("Please provide the appointment time.")
    if not isinstance(specialization, str):
        raise InvalidAppointmentDetails("Please provide the medical specialization.")
    specialization = " ".join(specialization.split())
    if not specialization or len(specialization) > 150:
        raise InvalidAppointmentDetails("Please provide the medical specialization.")
    if not isinstance(doctor_name, str):
        raise InvalidAppointmentDetails("Please provide the doctor's name.")
    doctor_name = " ".join(doctor_name.split())
    if len(doctor_name) > 150:
        raise InvalidAppointmentDetails("Please provide a valid doctor's name.")
    return patient_name, specialization, doctor_name


def _appointment_slot_lock_key(schedule_id: int, appointment_date: date) -> str:
    return f"appointment-slot:{schedule_id}:{appointment_date.isoformat()}"


def find_appointments_for_cancellation(
    patient_name: str,
    appointment_date: date,
    appointment_time: time,
    specialization: str,
    doctor_name: str = "",
    *,
    trace: FlowTrace | None = None,
) -> list[AppointmentConfirmation]:
    patient_name, specialization, doctor_name = _validate_cancellation_details(
        patient_name,
        appointment_date,
        appointment_time,
        specialization,
        doctor_name,
    )
    with connect_to_database() as connection:
        rows = _execute(
            connection,
            "PostgreSQL query (match appointment for cancellation)",
            _CANCELLATION_MATCH_QUERY,
            (
                patient_name,
                appointment_date,
                appointment_time,
                specialization,
                doctor_name,
                doctor_name,
            ),
            trace=trace,
            fetch="all",
        )
    return [AppointmentConfirmation(*row[:6]) for row in rows]


def cancel_appointment(
    patient_name: str,
    appointment_date: date,
    appointment_time: time,
    specialization: str,
    doctor_name: str = "",
    *,
    trace: FlowTrace | None = None,
) -> AppointmentConfirmation:
    patient_name, specialization, doctor_name = _validate_cancellation_details(
        patient_name,
        appointment_date,
        appointment_time,
        specialization,
        doctor_name,
    )
    with connect_to_database() as connection:
        rows = _execute(
            connection,
            "PostgreSQL query (lock appointment for cancellation)",
            _CANCELLATION_MATCH_QUERY.replace(
                "LIMIT 2",
                "FOR UPDATE OF appointment, patient\nLIMIT 2",
            ),
            (
                patient_name,
                appointment_date,
                appointment_time,
                specialization,
                doctor_name,
                doctor_name,
            ),
            trace=trace,
            fetch="all",
        )
        matches = [AppointmentConfirmation(*row[:6]) for row in rows]
        if not matches:
            raise AppointmentNotFound
        if len(matches) > 1:
            raise AmbiguousAppointment(matches)

        row = rows[0]
        _execute(
            connection,
            "PostgreSQL transaction lock (appointment slot)",
            "SELECT pg_advisory_xact_lock(hashtext(%s))",
            (_appointment_slot_lock_key(row[6], appointment_date),),
            trace=trace,
        )
        deleted = _execute(
            connection,
            "PostgreSQL delete (appointment only)",
            """
            DELETE FROM appointments
            WHERE id_appointment = %s
              AND id_patient = %s
            RETURNING id_appointment
            """,
            (row[0], row[7]),
            trace=trace,
            fetch="one",
        )
        if deleted is None:
            raise AppointmentNotFound

    return matches[0]


def book_appointment(
    patient_name: str,
    phone: str,
    doctor_name: str,
    appointment_date: date,
    appointment_time: time,
    *,
    trace: FlowTrace | None = None,
) -> AppointmentConfirmation:
    if (
        not isinstance(patient_name, str)
        or not isinstance(phone, str)
        or not isinstance(doctor_name, str)
    ):
        raise InvalidAppointmentDetails(
            "Please provide the patient's details and selected doctor."
        )
    patient_name = " ".join(patient_name.split())
    normalized_phone = re.sub(r"\D", "", phone)
    doctor_name = " ".join(doctor_name.split())
    if not patient_name or len(patient_name) > 150:
        raise InvalidAppointmentDetails("Please provide the patient's full name.")
    if not 7 <= len(normalized_phone) <= 15:
        raise InvalidAppointmentDetails(
            "Please provide a valid phone number with 7 to 15 digits."
        )
    if not doctor_name or len(doctor_name) > 150:
        raise InvalidAppointmentDetails("Please choose an available doctor.")
    if not isinstance(appointment_time, time):
        raise InvalidAppointmentDetails("Please choose an available appointment time.")
    if appointment_time.tzinfo is not None:
        raise InvalidAppointmentDetails("Appointment times must use clinic local time.")
    if not isinstance(appointment_date, date):
        raise InvalidAppointmentDetails("Please choose an available appointment slot.")

    try:
        with connect_to_database() as connection:
            slot = _execute(
                connection,
                "PostgreSQL query (schedule matching requested booking)",
                _SCHEDULE_BY_PREFERENCE_QUERY,
                (
                    doctor_name,
                    appointment_time,
                    appointment_date,
                    appointment_date,
                    appointment_date,
                ),
                trace=trace,
                fetch="one",
            )
            if slot is None:
                raise AppointmentSlotUnavailable

            schedule_id, doctor_id, doctor_name, specialization, start_time = slot
            _execute(
                connection,
                "PostgreSQL transaction lock (appointment slot)",
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (_appointment_slot_lock_key(schedule_id, appointment_date),),
                trace=trace,
            )
            patient_key = f"patient:{normalized_phone}:{patient_name.casefold()}"
            _execute(
                connection,
                "PostgreSQL transaction lock (patient)",
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (patient_key,),
                trace=trace,
            )
            patient = _execute(
                connection,
                "PostgreSQL query (find existing patient)",
                """
                SELECT id_patient
                FROM patients
                WHERE phone = %s
                  AND lower(full_name) = lower(%s)
                ORDER BY id_patient
                LIMIT 1
                """,
                (normalized_phone, patient_name),
                trace=trace,
                fetch="one",
            )
            if patient is not None:
                existing_appointment = _execute(
                    connection,
                    "PostgreSQL query (check existing appointment)",
                    """
                    SELECT
                        appointment.id_appointment,
                        patient.full_name,
                        doctor.full_name,
                        doctor.specialization,
                        appointment.appointment_date,
                        appointment.hour
                    FROM appointments AS appointment
                    JOIN patients AS patient
                      ON patient.id_patient = appointment.id_patient
                    JOIN doctors AS doctor
                      ON doctor.id_doctor = appointment.id_doctor
                    JOIN doctor_schedule AS schedule
                      ON schedule.id_schedule = appointment.id_schedule
                    WHERE appointment.id_patient = %s
                      AND appointment.id_schedule = %s
                      AND appointment.appointment_date = %s
                      AND appointment.appointment_date >= CURRENT_DATE
                      AND (
                          appointment.appointment_date > CURRENT_DATE
                          OR appointment.hour > LOCALTIME
                      )
                    """,
                    (patient[0], schedule_id, appointment_date),
                    trace=trace,
                    fetch="one",
                )
                if existing_appointment is not None:
                    return AppointmentConfirmation(*existing_appointment)

            slot = _execute(
                connection,
                "PostgreSQL query (recheck appointment availability)",
                _AVAILABLE_SLOT_QUERY,
                (
                    schedule_id,
                    appointment_date,
                    appointment_date,
                    appointment_date,
                    appointment_date,
                ),
                trace=trace,
                fetch="one",
            )
            if slot is None:
                raise AppointmentSlotUnavailable

            if patient is None:
                patient = _execute(
                    connection,
                    "PostgreSQL insert (create patient)",
                    """
                    INSERT INTO patients (full_name, phone)
                    VALUES (%s, %s)
                    RETURNING id_patient
                    """,
                    (patient_name, normalized_phone),
                    trace=trace,
                    fetch="one",
                )
                if patient is None:
                    raise RuntimeError("The patient record could not be created.")

            appointment = _execute(
                connection,
                "PostgreSQL insert (create appointment)",
                """
                INSERT INTO appointments (
                    id_patient,
                    id_doctor,
                    id_schedule,
                    appointment_date,
                    hour
                )
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id_appointment
                """,
                (patient[0], doctor_id, schedule_id, appointment_date, start_time),
                trace=trace,
                fetch="one",
            )
            if appointment is None:
                raise AppointmentSlotUnavailable

            return AppointmentConfirmation(
                appointment_id=appointment[0],
                patient_name=patient_name,
                doctor_name=doctor_name,
                specialization=specialization,
                appointment_date=appointment_date,
                start_time=start_time,
            )
    except psycopg.errors.UniqueViolation as error:
        raise AppointmentSlotUnavailable from error
