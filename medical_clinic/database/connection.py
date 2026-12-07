import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def get_database_url() -> str:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is not set. Copy .env.example to .env and configure it."
        )
    return database_url


def connect_to_database() -> psycopg.Connection:
    return psycopg.connect(get_database_url())


def check_database_connection() -> None:
    with connect_to_database() as connection:
        connection.execute("SELECT 1").fetchone()
