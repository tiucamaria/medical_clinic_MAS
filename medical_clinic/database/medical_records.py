from database.connection import get_connection


def upsert_patient_medical_record(
    patient_id,
    conditions=None,
    current_treatment=None,
    allergies=None
):
    query = """
        INSERT INTO medical_records (
            patient_id,
            conditions,
            current_treatment,
            allergies
        )
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (patient_id) DO UPDATE
        SET conditions = COALESCE(
                EXCLUDED.conditions,
                medical_records.conditions
            ),
            current_treatment = COALESCE(
                EXCLUDED.current_treatment,
                medical_records.current_treatment
            ),
            allergies = COALESCE(
                EXCLUDED.allergies,
                medical_records.allergies
            ),
            updated_at = NOW()
        RETURNING record_id;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                query,
                (
                    patient_id,
                    conditions,
                    current_treatment,
                    allergies
                )
            )
            return cur.fetchone()[0]


def get_patient_medical_records(patient_id):
    query = """
        SELECT
            record_id,
            patient_id,
            conditions,
            current_treatment,
            allergies,
            updated_at
        FROM medical_records
        WHERE patient_id = %s;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (patient_id,))
            return cur.fetchone()


def add_medical_record_entry(
    record_id,
    doctor_id,
    appointment_id=None,
    diagnosis=None,
    treatment=None,
    notes=None
):
    query = """
        INSERT INTO medical_record_entries (
            record_id,
            doctor_id,
            appointment_id,
            diagnosis,
            treatment,
            notes
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING entry_id;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                query,
                (
                    record_id,
                    doctor_id,
                    appointment_id,
                    diagnosis,
                    treatment,
                    notes
                )
            )
            return cur.fetchone()[0]


def get_medical_record_entries(record_id):
    query = """
        SELECT
            entry_id,
            record_id,
            doctor_id,
            appointment_id,
            diagnosis,
            treatment,
            notes,
            created_at
        FROM medical_record_entries
        WHERE record_id = %s
        ORDER BY created_at DESC;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (record_id,))
            return cur.fetchall()


def delete_medical_record_entry(entry_id):
    query = """
        DELETE FROM medical_record_entries
        WHERE entry_id = %s
        RETURNING entry_id;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (entry_id,))
            return cur.fetchone() is not None


def delete_medical_record(record_id):
    query = """
        DELETE FROM medical_records
        WHERE record_id = %s
        RETURNING record_id;
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (record_id,))
            return cur.fetchone() is not None
