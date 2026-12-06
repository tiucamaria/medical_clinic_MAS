
from database.connection import get_connection


def create_patient(
    first_name,
    last_name,
    date_of_birth,
    phone,
    email=None,
    address=None
):
    query = """
        INSERT INTO patients (
            first_name, last_name, date_of_birth,
            phone, email, address
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING patient_id;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                query,
                (first_name, last_name, date_of_birth,
                 phone, email, address)
            )
            return cur.fetchone()[0]


def get_patient_by_id(patient_id):
    query = """
        SELECT
            patient_id,
            first_name,
            last_name,
            date_of_birth,
            phone,
            email,
            address,
            age
        FROM patient_details
        WHERE patient_id = %s;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (patient_id,))
            return cur.fetchone()


def search_patients(search_term):
    """
    Search patients by first name, last name, or full name.
    Returns matching patient records.
    """
    search_term = search_term.strip()

    query = """
        SELECT
            patient_id,
            first_name,
            last_name,
            date_of_birth,
            phone,
            email,
            age
        FROM patient_details
        WHERE
            first_name ILIKE %s
            OR last_name ILIKE %s
            OR CONCAT(first_name, ' ', last_name) ILIKE %s
            OR CONCAT(last_name, ' ', first_name) ILIKE %s
        ORDER BY first_name, last_name
    """

    search_pattern = f"%{search_term}%"

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                query,
                (
                    search_pattern,
                    search_pattern,
                    search_pattern,
                    search_pattern
                )
            )
            return cur.fetchall()


def update_patient(
    patient_id,
    first_name=None,
    last_name=None,
    date_of_birth=None,
    phone=None,
    email=None,
    address=None
):
    fields = {
        "first_name": first_name,
        "last_name": last_name,
        "date_of_birth": date_of_birth,
        "phone": phone,
        "email": email,
        "address": address
    }

    updates = {
        key: value
        for key, value in fields.items()
        if value is not None
    }

    if not updates:
        return False

    # Column names come only from the fixed allowlist above.
    set_clause = ", ".join(
        f"{column} = %s" for column in updates
    )

    query = f"""
        UPDATE patients
        SET {set_clause}
        WHERE patient_id = %s
        RETURNING patient_id;
    """

    values = list(updates.values()) + [patient_id]

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, values)
            return cur.fetchone() is not None


def get_all_patients(limit=100):
    query = """
        SELECT patient_id, first_name, last_name,
               date_of_birth, phone, email, age
        FROM patient_details
        ORDER BY last_name, first_name
        LIMIT %s;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (limit,))
            return cur.fetchall()
