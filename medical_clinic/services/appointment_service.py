import re
from datetime import date, time
from typing import NamedTuple

import psycopg

from database.connection import connect_to_database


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


class InvalidAppointmentDetails(Exception):
    pass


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


def get_available_slots(days_ahead: int = 30, limit: int = 100) -> list[AvailableSlot]:
    if days_ahead < 0:
        raise ValueError("days_ahead must not be negative.")
    if limit < 1:
        raise ValueError("limit must be positive.")

    with connect_to_database() as connection:
        rows = connection.execute(
            _AVAILABLE_SLOTS_QUERY,
            (days_ahead, limit),
        ).fetchall()
    return [AvailableSlot(*row) for row in rows]


def book_appointment(
    patient_name: str,
    phone: str,
    doctor_name: str,
    appointment_date: date,
    appointment_time: time,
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
            slot = connection.execute(
                _SCHEDULE_BY_PREFERENCE_QUERY,
                (
                    doctor_name,
                    appointment_time,
                    appointment_date,
                    appointment_date,
                    appointment_date,
                ),
            ).fetchone()
            if slot is None:
                raise AppointmentSlotUnavailable

            schedule_id, doctor_id, doctor_name, specialization, start_time = slot
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (f"appointment-slot:{schedule_id}:{appointment_date.isoformat()}",),
            )
            patient_key = f"patient:{normalized_phone}:{patient_name.casefold()}"
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (patient_key,),
            )
            patient = connection.execute(
                """
                SELECT id_patient
                FROM patients
                WHERE phone = %s
                  AND lower(full_name) = lower(%s)
                ORDER BY id_patient
                LIMIT 1
                """,
                (normalized_phone, patient_name),
            ).fetchone()
            if patient is not None:
                existing_appointment = connection.execute(
                    """
                    SELECT
                        appointment.id_appointment,
                        patient.full_name,
                        doctor.full_name,
                        doctor.specialization,
                        appointment.appointment_date,
                        schedule.start_time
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
                          OR schedule.start_time > LOCALTIME
                      )
                    """,
                    (patient[0], schedule_id, appointment_date),
                ).fetchone()
                if existing_appointment is not None:
                    return AppointmentConfirmation(*existing_appointment)

            slot = connection.execute(
                _AVAILABLE_SLOT_QUERY,
                (
                    schedule_id,
                    appointment_date,
                    appointment_date,
                    appointment_date,
                    appointment_date,
                ),
            ).fetchone()
            if slot is None:
                raise AppointmentSlotUnavailable

            if patient is None:
                patient = connection.execute(
                    """
                    INSERT INTO patients (full_name, phone)
                    VALUES (%s, %s)
                    RETURNING id_patient
                    """,
                    (patient_name, normalized_phone),
                ).fetchone()
                if patient is None:
                    raise RuntimeError("The patient record could not be created.")

            appointment = connection.execute(
                """
                INSERT INTO appointments (
                    id_patient,
                    id_doctor,
                    id_schedule,
                    appointment_date
                )
                VALUES (%s, %s, %s, %s)
                RETURNING id_appointment
                """,
                (patient[0], doctor_id, schedule_id, appointment_date),
            ).fetchone()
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
