
import os

from importlib import import_module

psycopg = import_module("psycopg")
from dotenv import load_dotenv

load_dotenv()


def get_connection():
    """
    Create and return a PostgreSQL connection.
    """
    return psycopg.connect(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        connect_timeout=10,
    )


def test_connection():
    """
    Test the connection and return the database name.
    """
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT current_database();")
                database_name = cur.fetchone()[0]

        return True, f"Successfully connected to: {database_name}"

    except psycopg.Error as error:
        return False, f"Database connection failed: {error}"
