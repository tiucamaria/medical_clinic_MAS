from pathlib import Path

import psycopg

from .connection import get_database_url


def initialize_database() -> None:
    schema_path = Path(__file__).with_name("schema.sql")
    schema = schema_path.read_text(encoding="utf-8")

    with psycopg.connect(get_database_url()) as connection:
        connection.execute(schema, prepare=False)


if __name__ == "__main__":
    initialize_database()
    print("Clinic database schema initialized.")
