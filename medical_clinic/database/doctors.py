from database.connection import get_connection


def get_all_specialties():
    query = """
        SELECT specialty_id, name, description
        FROM specialties
        ORDER BY name;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query)
            return cur.fetchall()


def create_doctor(
    first_name,
    last_name,
    phone,
    email=None,
    specialty_ids=()
):
    insert_doctor = """
        INSERT INTO doctors (first_name, last_name, email, phone)
        VALUES (%s, %s, %s, %s)
        RETURNING doctor_id;
    """
    insert_specialty = """
        INSERT INTO doctor_specialties (doctor_id, specialty_id)
        VALUES (%s, %s);
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                insert_doctor,
                (first_name, last_name, email, phone)
            )
            doctor_id = cur.fetchone()[0]

            for specialty_id in specialty_ids:
                cur.execute(
                    insert_specialty,
                    (doctor_id, specialty_id)
                )

            return doctor_id


def get_doctor_by_id(doctor_id):
    query = """
        SELECT
            d.doctor_id,
            d.first_name,
            d.last_name,
            d.phone,
            d.email,
            ARRAY_REMOVE(ARRAY_AGG(DISTINCT s.name), NULL) AS specialties
        FROM doctors d
        LEFT JOIN doctor_specialties ds ON ds.doctor_id = d.doctor_id
        LEFT JOIN specialties s ON s.specialty_id = ds.specialty_id
        WHERE d.doctor_id = %s
        GROUP BY d.doctor_id;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (doctor_id,))
            return cur.fetchone()


def get_all_doctors():
    query = """
        SELECT
            d.doctor_id,
            d.first_name,
            d.last_name,
            d.phone,
            d.email,
            ARRAY_REMOVE(ARRAY_AGG(DISTINCT s.name), NULL) AS specialties
        FROM doctors d
        LEFT JOIN doctor_specialties ds ON ds.doctor_id = d.doctor_id
        LEFT JOIN specialties s ON s.specialty_id = ds.specialty_id
        GROUP BY d.doctor_id
        ORDER BY d.last_name, d.first_name;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query)
            return cur.fetchall()


def get_doctors_by_specialty(specialty):
    query = """
        SELECT
            d.doctor_id,
            d.first_name,
            d.last_name,
            d.phone,
            d.email,
            ARRAY_REMOVE(ARRAY_AGG(DISTINCT all_specialties.name), NULL)
                AS specialties
        FROM doctors d
        JOIN doctor_specialties matching
            ON matching.doctor_id = d.doctor_id
        JOIN specialties requested
            ON requested.specialty_id = matching.specialty_id
        LEFT JOIN doctor_specialties all_links
            ON all_links.doctor_id = d.doctor_id
        LEFT JOIN specialties all_specialties
            ON all_specialties.specialty_id = all_links.specialty_id
        WHERE requested.name ILIKE %s
        GROUP BY d.doctor_id
        ORDER BY d.last_name, d.first_name;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (specialty,))
            return cur.fetchall()


def update_doctor(
    doctor_id,
    first_name=None,
    last_name=None,
    phone=None,
    email=None,
    specialty_ids=None
):
    fields = {
        "first_name": first_name,
        "last_name": last_name,
        "phone": phone,
        "email": email,
    }
    updates = {
        column: value
        for column, value in fields.items()
        if value is not None
    }

    if not updates and specialty_ids is None:
        return False

    insert_specialty = """
        INSERT INTO doctor_specialties (doctor_id, specialty_id)
        VALUES (%s, %s);
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            if updates:
                set_clause = ", ".join(
                    f"{column} = %s" for column in updates
                )
                cur.execute(
                    f"""
                    UPDATE doctors
                    SET {set_clause}
                    WHERE doctor_id = %s
                    RETURNING doctor_id;
                    """,
                    list(updates.values()) + [doctor_id]
                )
                if cur.fetchone() is None:
                    return False
            else:
                cur.execute(
                    "SELECT doctor_id FROM doctors WHERE doctor_id = %s;",
                    (doctor_id,)
                )
                if cur.fetchone() is None:
                    return False

            if specialty_ids is not None:
                cur.execute(
                    "DELETE FROM doctor_specialties WHERE doctor_id = %s;",
                    (doctor_id,)
                )
                for specialty_id in specialty_ids:
                    cur.execute(
                        insert_specialty,
                        (doctor_id, specialty_id)
                    )

            return True
