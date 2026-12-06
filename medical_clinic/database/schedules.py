from database.connection import get_connection


def add_doctor_schedule(
    doctor_id,
    weekday,
    start_time,
    end_time,
    valid_from=None,
    valid_until=None
):
    query = """
        INSERT INTO doctor_availability (
            doctor_id,
            weekday,
            start_time,
            end_time,
            valid_from,
            valid_until
        )
        VALUES (
            %s,
            %s,
            %s,
            %s,
            COALESCE(%s, CURRENT_DATE),
            %s
        )
        RETURNING availability_id;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                query,
                (
                    doctor_id,
                    weekday,
                    start_time,
                    end_time,
                    valid_from,
                    valid_until
                )
            )
            return cur.fetchone()[0]


def get_doctor_schedule(doctor_id):
    query = """
        SELECT
            availability_id,
            weekday,
            start_time,
            end_time,
            valid_from,
            valid_until
        FROM doctor_availability
        WHERE doctor_id = %s
        ORDER BY weekday, start_time;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (doctor_id,))
            return cur.fetchall()


def get_all_doctor_schedules():
    query = """
        SELECT
            a.availability_id,
            d.doctor_id,
            d.first_name,
            d.last_name,
            a.weekday,
            a.start_time,
            a.end_time,
            a.valid_from,
            a.valid_until
        FROM doctor_availability a
        JOIN doctors d ON d.doctor_id = a.doctor_id
        WHERE a.valid_until IS NULL OR a.valid_until >= CURRENT_DATE
        ORDER BY d.last_name, d.first_name, a.weekday, a.start_time;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query)
            return cur.fetchall()


def update_doctor_schedule(
    availability_id,
    weekday=None,
    start_time=None,
    end_time=None,
    valid_from=None,
    valid_until=None
):
    fields = {
        "weekday": weekday,
        "start_time": start_time,
        "end_time": end_time,
        "valid_from": valid_from,
        "valid_until": valid_until,
    }
    updates = {
        column: value
        for column, value in fields.items()
        if value is not None
    }

    if not updates:
        return False

    set_clause = ", ".join(
        f"{column} = %s" for column in updates
    )
    query = f"""
        UPDATE doctor_availability
        SET {set_clause}
        WHERE availability_id = %s
        RETURNING availability_id;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                query,
                list(updates.values()) + [availability_id]
            )
            return cur.fetchone() is not None


def delete_doctor_schedule(availability_id):
    query = """
        DELETE FROM doctor_availability
        WHERE availability_id = %s
        RETURNING availability_id;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (availability_id,))
            return cur.fetchone() is not None


def add_doctor_schedule_exception(
    doctor_id,
    exception_date,
    start_time=None,
    end_time=None,
    is_available=False,
    reason=None
):
    query = """
        INSERT INTO doctor_schedule_exceptions (
            doctor_id,
            exception_date,
            start_time,
            end_time,
            is_available,
            reason
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING exception_id;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                query,
                (
                    doctor_id,
                    exception_date,
                    start_time,
                    end_time,
                    is_available,
                    reason
                )
            )
            return cur.fetchone()[0]


def get_doctor_schedule_exceptions(doctor_id):
    query = """
        SELECT
            exception_id,
            exception_date,
            start_time,
            end_time,
            is_available,
            reason
        FROM doctor_schedule_exceptions
        WHERE doctor_id = %s
        ORDER BY exception_date, start_time;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (doctor_id,))
            return cur.fetchall()


def get_all_doctor_schedule_exceptions():
    query = """
        SELECT
            e.exception_id,
            d.doctor_id,
            d.first_name,
            d.last_name,
            e.exception_date,
            e.start_time,
            e.end_time,
            e.is_available,
            e.reason
        FROM doctor_schedule_exceptions e
        JOIN doctors d ON d.doctor_id = e.doctor_id
        WHERE e.exception_date >= CURRENT_DATE
        ORDER BY d.last_name, d.first_name, e.exception_date, e.start_time;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query)
            return cur.fetchall()


def delete_doctor_schedule_exception(exception_id):
    query = """
        DELETE FROM doctor_schedule_exceptions
        WHERE exception_id = %s
        RETURNING exception_id;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (exception_id,))
            return cur.fetchone() is not None
