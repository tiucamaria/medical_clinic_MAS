from database.connection import get_connection


_SERVICE_SELECT = """
    SELECT
        s.service_id,
        s.name,
        s.service_type,
        s.duration_minutes,
        specialty.name AS specialty,
        current_price.amount,
        current_price.currency,
        s.is_active
    FROM services s
    JOIN specialties specialty
        ON specialty.specialty_id = s.specialty_id
    LEFT JOIN LATERAL (
        SELECT amount, currency
        FROM service_prices
        WHERE service_id = s.service_id
          AND valid_from <= CURRENT_DATE
          AND (valid_until IS NULL OR valid_until >= CURRENT_DATE)
        ORDER BY valid_from DESC, price_id DESC
        LIMIT 1
    ) current_price ON TRUE
"""


def create_service(
    specialty_id,
    name,
    service_type,
    duration_minutes,
    amount,
    currency="RON"
):
    insert_service = """
        INSERT INTO services (
            specialty_id,
            name,
            service_type,
            duration_minutes
        )
        VALUES (%s, %s, %s, %s)
        RETURNING service_id;
    """
    insert_price = """
        INSERT INTO service_prices (service_id, amount, currency)
        VALUES (%s, %s, %s);
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                insert_service,
                (specialty_id, name, service_type, duration_minutes)
            )
            service_id = cur.fetchone()[0]
            cur.execute(insert_price, (service_id, amount, currency))
            return service_id


def get_all_services():
    query = _SERVICE_SELECT + """
        WHERE s.is_active = TRUE
        ORDER BY specialty.name, s.name;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query)
            return cur.fetchall()


def get_service_by_id(service_id):
    query = _SERVICE_SELECT + """
        WHERE s.service_id = %s;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (service_id,))
            return cur.fetchone()


def update_service(
    service_id,
    specialty_id=None,
    name=None,
    service_type=None,
    duration_minutes=None,
    is_active=None,
    amount=None,
    currency=None
):
    fields = {
        "specialty_id": specialty_id,
        "name": name,
        "service_type": service_type,
        "duration_minutes": duration_minutes,
        "is_active": is_active,
    }
    updates = {
        column: value
        for column, value in fields.items()
        if value is not None
    }

    if not updates and amount is None:
        return False

    with get_connection() as conn:
        with conn.cursor() as cur:
            if updates:
                set_clause = ", ".join(
                    f"{column} = %s" for column in updates
                )
                cur.execute(
                    f"""
                    UPDATE services
                    SET {set_clause}
                    WHERE service_id = %s
                    RETURNING service_id;
                    """,
                    list(updates.values()) + [service_id]
                )
                if cur.fetchone() is None:
                    return False
            else:
                cur.execute(
                    "SELECT service_id FROM services WHERE service_id = %s;",
                    (service_id,)
                )
                if cur.fetchone() is None:
                    return False

            if amount is not None:
                cur.execute(
                    """
                    UPDATE service_prices
                    SET valid_until = CURRENT_DATE - 1
                    WHERE service_id = %s
                      AND valid_from < CURRENT_DATE
                      AND (valid_until IS NULL OR valid_until >= CURRENT_DATE);
                    """,
                    (service_id,)
                )
                cur.execute(
                    """
                    UPDATE service_prices
                    SET amount = %s,
                        currency = COALESCE(%s, currency)
                    WHERE service_id = %s
                      AND valid_from = CURRENT_DATE;
                    """,
                    (amount, currency, service_id)
                )
                if cur.rowcount == 0:
                    cur.execute(
                        """
                        INSERT INTO service_prices (
                            service_id,
                            amount,
                            currency,
                            valid_from
                        )
                        VALUES (%s, %s, COALESCE(%s, 'RON'), CURRENT_DATE);
                        """,
                        (service_id, amount, currency)
                    )

            return True


def deactivate_service(service_id):
    query = """
        UPDATE services
        SET is_active = FALSE
        WHERE service_id = %s
        RETURNING service_id;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (service_id,))
            return cur.fetchone() is not None
