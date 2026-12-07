from datetime import timedelta

from database.connection import get_connection


def _is_exclusion_violation(error):
    return getattr(error, "sqlstate", None) == "23P01"


def _get_booking_price_and_validate_slot(
    cur,
    doctor_id,
    service_id,
    start_at,
    end_at
):
    if end_at <= start_at:
        raise ValueError("Appointment end time must be after start time.")

    if start_at.date() != end_at.date():
        raise ValueError("Appointments must start and end on the same date.")

    cur.execute(
        """
        SELECT
            s.duration_minutes,
            current_price.amount
        FROM services s
        JOIN doctor_specialties ds
            ON ds.specialty_id = s.specialty_id
           AND ds.doctor_id = %s
        JOIN LATERAL (
            SELECT amount
            FROM service_prices
            WHERE service_id = s.service_id
              AND valid_from <= CURRENT_DATE
              AND (valid_until IS NULL OR valid_until >= CURRENT_DATE)
            ORDER BY valid_from DESC, price_id DESC
            LIMIT 1
        ) current_price ON TRUE
        WHERE s.service_id = %s
          AND s.is_active = TRUE;
        """,
        (doctor_id, service_id)
    )
    service = cur.fetchone()
    if service is None:
        raise ValueError(
            "The selected service is inactive, has no current price, "
            "or is not offered by this doctor."
        )

    duration_minutes, price = service
    if end_at - start_at != timedelta(minutes=duration_minutes):
        raise ValueError(
            f"The selected service requires an appointment "
            f"of {duration_minutes} minutes."
        )

    cur.execute(
        """
        WITH requested_slot AS (
            SELECT %s::timestamptz AS start_at,
                   %s::timestamptz AS end_at
        )
        SELECT (
            (
                EXISTS (
                    SELECT 1
                    FROM doctor_availability a
                    CROSS JOIN requested_slot slot
                    WHERE a.doctor_id = %s
                      AND a.weekday =
                          EXTRACT(ISODOW FROM slot.start_at)::smallint
                      AND a.valid_from <= slot.start_at::date
                      AND (
                          a.valid_until IS NULL
                          OR a.valid_until >= slot.start_at::date
                      )
                      AND slot.start_at::time >= a.start_time
                      AND slot.end_at::time <= a.end_time
                )
                OR EXISTS (
                    SELECT 1
                    FROM doctor_schedule_exceptions e
                    CROSS JOIN requested_slot slot
                    WHERE e.doctor_id = %s
                      AND e.exception_date = slot.start_at::date
                      AND e.is_available = TRUE
                      AND (
                          e.start_time IS NULL
                          OR (
                              slot.start_at::time >= e.start_time
                              AND slot.end_at::time <= e.end_time
                          )
                      )
                )
            )
            AND NOT EXISTS (
                SELECT 1
                FROM doctor_schedule_exceptions e
                CROSS JOIN requested_slot slot
                WHERE e.doctor_id = %s
                  AND e.exception_date = slot.start_at::date
                  AND e.is_available = FALSE
                  AND (
                      e.start_time IS NULL
                      OR (
                          slot.start_at::time < e.end_time
                          AND slot.end_at::time > e.start_time
                      )
                  )
            )
        );
        """,
        (start_at, end_at, doctor_id, doctor_id, doctor_id)
    )
    if not cur.fetchone()[0]:
        raise ValueError(
            "The selected time is outside the doctor's availability "
            "or conflicts with a schedule exception."
        )

    return price


def book_appointment(
    patient_id,
    doctor_id,
    service_id,
    start_at,
    end_at,
    notes=None
):
    insert_query = """
        INSERT INTO appointments (
            patient_id,
            doctor_id,
            service_id,
            start_at,
            end_at,
            price_at_booking,
            notes
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING appointment_id;
    """

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                price = _get_booking_price_and_validate_slot(
                    cur,
                    doctor_id,
                    service_id,
                    start_at,
                    end_at
                )
                cur.execute(
                    insert_query,
                    (
                        patient_id,
                        doctor_id,
                        service_id,
                        start_at,
                        end_at,
                        price,
                        notes
                    )
                )
                return cur.fetchone()[0]

    except Exception as error:
        if _is_exclusion_violation(error):
            return None
        raise


def get_available_appointment_slots(
    service_id,
    appointment_date,
    doctor_id=None,
    exclude_appointment_id=None
):
    query = """
        WITH request AS (
            SELECT
                %s::uuid AS service_id,
                %s::date AS appointment_date,
                %s::uuid AS doctor_id,
                %s::uuid AS exclude_appointment_id
        ),
        service AS (
            SELECT
                s.service_id,
                s.name AS service_name,
                s.duration_minutes,
                s.specialty_id,
                current_price.amount,
                current_price.currency
            FROM request r
            JOIN services s ON s.service_id = r.service_id
            JOIN LATERAL (
                SELECT amount, currency
                FROM service_prices
                WHERE service_id = s.service_id
                  AND valid_from <= CURRENT_DATE
                  AND (valid_until IS NULL OR valid_until >= CURRENT_DATE)
                ORDER BY valid_from DESC, price_id DESC
                LIMIT 1
            ) current_price ON TRUE
            WHERE s.is_active = TRUE
        ),
        availability_windows AS (
            SELECT
                d.doctor_id,
                d.first_name AS doctor_first_name,
                d.last_name AS doctor_last_name,
                s.service_id,
                s.service_name,
                s.duration_minutes,
                s.amount,
                s.currency,
                r.appointment_date + a.start_time AS window_start,
                r.appointment_date + a.end_time AS window_end
            FROM request r
            JOIN service s ON TRUE
            JOIN doctor_specialties ds
                ON ds.specialty_id = s.specialty_id
            JOIN doctors d ON d.doctor_id = ds.doctor_id
            JOIN doctor_availability a ON a.doctor_id = d.doctor_id
            WHERE a.weekday =
                      EXTRACT(ISODOW FROM r.appointment_date)::smallint
              AND a.valid_from <= r.appointment_date
              AND (
                  a.valid_until IS NULL
                  OR a.valid_until >= r.appointment_date
              )
              AND (r.doctor_id IS NULL OR d.doctor_id = r.doctor_id)

            UNION ALL

            SELECT
                d.doctor_id,
                d.first_name AS doctor_first_name,
                d.last_name AS doctor_last_name,
                s.service_id,
                s.service_name,
                s.duration_minutes,
                s.amount,
                s.currency,
                r.appointment_date
                    + COALESCE(e.start_time, TIME '00:00') AS window_start,
                r.appointment_date
                    + COALESCE(e.end_time, TIME '24:00') AS window_end
            FROM request r
            JOIN service s ON TRUE
            JOIN doctor_specialties ds
                ON ds.specialty_id = s.specialty_id
            JOIN doctors d ON d.doctor_id = ds.doctor_id
            JOIN doctor_schedule_exceptions e
                ON e.doctor_id = d.doctor_id
               AND e.exception_date = r.appointment_date
               AND e.is_available = TRUE
            WHERE (r.doctor_id IS NULL OR d.doctor_id = r.doctor_id)
        ),
        candidate_slots AS (
            SELECT DISTINCT
                w.doctor_id,
                w.doctor_first_name,
                w.doctor_last_name,
                w.service_id,
                w.service_name,
                w.duration_minutes,
                w.amount,
                w.currency,
                generated.start_at AS local_start,
                generated.start_at
                    + make_interval(mins => w.duration_minutes) AS local_end
            FROM availability_windows w
            CROSS JOIN LATERAL generate_series(
                w.window_start,
                w.window_end - make_interval(mins => w.duration_minutes),
                make_interval(mins => w.duration_minutes)
            ) AS generated(start_at)
        )
        SELECT
            slot.doctor_id,
            slot.doctor_first_name,
            slot.doctor_last_name,
            slot.service_id,
            slot.service_name,
            slot.duration_minutes,
            slot.amount,
            slot.currency,
            slot.local_start
                AT TIME ZONE current_setting('TIMEZONE') AS start_at,
            slot.local_end
                AT TIME ZONE current_setting('TIMEZONE') AS end_at
        FROM candidate_slots slot
        CROSS JOIN request r
        WHERE r.appointment_date >= CURRENT_DATE
          AND slot.local_end::date = r.appointment_date
          AND slot.local_start > LOCALTIMESTAMP
          AND NOT EXISTS (
              SELECT 1
              FROM appointments a
              WHERE a.doctor_id = slot.doctor_id
                AND (
                    r.exclude_appointment_id IS NULL
                    OR a.appointment_id <> r.exclude_appointment_id
                )
                AND a.status IN ('scheduled', 'confirmed', 'checked_in')
                AND tstzrange(a.start_at, a.end_at, '[)')
                    && tstzrange(
                        slot.local_start
                            AT TIME ZONE current_setting('TIMEZONE'),
                        slot.local_end
                            AT TIME ZONE current_setting('TIMEZONE'),
                        '[)'
                    )
          )
          AND NOT EXISTS (
              SELECT 1
              FROM doctor_schedule_exceptions e
              WHERE e.doctor_id = slot.doctor_id
                AND e.exception_date = r.appointment_date
                AND e.is_available = FALSE
                AND (
                    e.start_time IS NULL
                    OR (
                        slot.local_start::time < e.end_time
                        AND slot.local_end::time > e.start_time
                    )
                )
          )
        ORDER BY start_at, slot.doctor_last_name, slot.doctor_first_name;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                query,
                (
                    service_id,
                    appointment_date,
                    doctor_id,
                    exclude_appointment_id,
                )
            )
            return [
                {
                    "doctor_id": row[0],
                    "doctor_first_name": row[1],
                    "doctor_last_name": row[2],
                    "service_id": row[3],
                    "service_name": row[4],
                    "duration_minutes": row[5],
                    "price": row[6],
                    "currency": row[7],
                    "start_at": row[8],
                    "end_at": row[9],
                }
                for row in cur.fetchall()
            ]


def get_appointment_by_id(appointment_id):
    query = """
        SELECT
            a.appointment_id,
            a.patient_id,
            p.first_name,
            p.last_name,
            a.doctor_id,
            d.first_name AS doctor_first_name,
            d.last_name AS doctor_last_name,
            specialty.name AS specialty,
            a.service_id,
            s.name AS service_name,
            a.start_at,
            a.end_at,
            a.status,
            a.price_at_booking,
            a.notes
        FROM appointments a
        JOIN patients p ON p.patient_id = a.patient_id
        JOIN doctors d ON d.doctor_id = a.doctor_id
        JOIN services s ON s.service_id = a.service_id
        JOIN specialties specialty
            ON specialty.specialty_id = s.specialty_id
        WHERE a.appointment_id = %s;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (appointment_id,))
            return cur.fetchone()


def get_patient_appointments(patient_id, upcoming_only=False):
    upcoming_filter = (
        """
        AND a.start_at > CURRENT_TIMESTAMP
        AND a.status IN ('scheduled', 'confirmed')
        """
        if upcoming_only
        else ""
    )
    order_by = "a.start_at ASC" if upcoming_only else "a.start_at DESC"
    query = """
        SELECT
            a.appointment_id,
            d.first_name,
            d.last_name,
            specialty.name AS specialty,
            s.name AS service_name,
            a.start_at,
            a.end_at,
            a.status,
            a.price_at_booking,
            a.notes,
            a.doctor_id,
            a.service_id
        FROM appointments a
        JOIN doctors d ON d.doctor_id = a.doctor_id
        JOIN services s ON s.service_id = a.service_id
        JOIN specialties specialty
            ON specialty.specialty_id = s.specialty_id
        WHERE a.patient_id = %s
        {upcoming_filter}
        ORDER BY {order_by};
    """.format(
        upcoming_filter=upcoming_filter,
        order_by=order_by,
    )

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (patient_id,))
            return cur.fetchall()


def get_doctor_appointments(doctor_id, appointment_date):
    query = """
        SELECT
            a.appointment_id,
            p.first_name,
            p.last_name,
            s.name AS service_name,
            a.start_at,
            a.end_at,
            a.status,
            a.notes
        FROM appointments a
        JOIN patients p ON p.patient_id = a.patient_id
        JOIN services s ON s.service_id = a.service_id
        WHERE a.doctor_id = %s
          AND a.start_at::date = %s
          AND a.status IN ('scheduled', 'confirmed', 'checked_in')
        ORDER BY a.start_at;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (doctor_id, appointment_date))
            return cur.fetchall()


def get_all_appointments(limit=100):
    query = """
        SELECT
            a.appointment_id,
            p.first_name,
            p.last_name,
            d.first_name AS doctor_first_name,
            d.last_name AS doctor_last_name,
            s.name AS service_name,
            a.start_at,
            a.end_at,
            a.status,
            a.price_at_booking,
            a.notes
        FROM appointments a
        JOIN patients p ON p.patient_id = a.patient_id
        JOIN doctors d ON d.doctor_id = a.doctor_id
        JOIN services s ON s.service_id = a.service_id
        ORDER BY a.start_at DESC
        LIMIT %s;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (limit,))
            return cur.fetchall()


def update_appointment_status(appointment_id, status):
    allowed_statuses = {
        "scheduled",
        "confirmed",
        "checked_in",
        "completed",
        "cancelled",
        "no_show",
    }

    if status not in allowed_statuses:
        raise ValueError("Invalid appointment status.")

    query = """
        UPDATE appointments
        SET status = %s
        WHERE appointment_id = %s
        RETURNING appointment_id;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (status, appointment_id))
            return cur.fetchone() is not None


def cancel_appointment(appointment_id, patient_id):
    query = """
        UPDATE appointments
        SET status = 'cancelled'
        WHERE appointment_id = %s
          AND patient_id = %s
          AND start_at > CURRENT_TIMESTAMP
          AND status IN ('scheduled', 'confirmed')
        RETURNING appointment_id;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (appointment_id, patient_id))
            return cur.fetchone() is not None


def reschedule_appointment(
    appointment_id,
    patient_id,
    new_start_at,
    new_end_at
):
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT doctor_id, service_id
                    FROM appointments
                    WHERE appointment_id = %s
                      AND patient_id = %s
                      AND start_at > CURRENT_TIMESTAMP
                      AND status IN ('scheduled', 'confirmed')
                    FOR UPDATE;
                    """,
                    (appointment_id, patient_id)
                )
                appointment = cur.fetchone()
                if appointment is None:
                    return False

                doctor_id, service_id = appointment
                _get_booking_price_and_validate_slot(
                    cur,
                    doctor_id,
                    service_id,
                    new_start_at,
                    new_end_at
                )

                cur.execute(
                    """
                    UPDATE appointments
                    SET start_at = %s,
                        end_at = %s,
                        status = 'scheduled'
                    WHERE appointment_id = %s
                      AND patient_id = %s
                      AND start_at > CURRENT_TIMESTAMP
                      AND status IN ('scheduled', 'confirmed')
                    RETURNING appointment_id;
                    """,
                    (
                        new_start_at,
                        new_end_at,
                        appointment_id,
                        patient_id,
                    )
                )
                return cur.fetchone() is not None

    except Exception as error:
        if _is_exclusion_violation(error):
            return False
        raise
