from decimal import Decimal
from typing import NamedTuple

from database.connection import connect_to_database
from flow_trace import FlowTrace, traced_call


class ProcedurePrice(NamedTuple):
    specialization: str
    procedure_name: str
    price: Decimal
    currency: str


_PROCEDURE_PRICES_QUERY = """
SELECT specialization, procedure_name, price, currency
FROM procedure_prices
ORDER BY specialization, procedure_name
"""


def get_procedure_prices(
    *,
    trace: FlowTrace | None = None,
) -> list[ProcedurePrice]:
    with connect_to_database() as connection:
        rows = traced_call(
            trace,
            "PostgreSQL query (procedure prices)",
            {"sql": _PROCEDURE_PRICES_QUERY, "parameters": []},
            lambda: connection.execute(_PROCEDURE_PRICES_QUERY).fetchall(),
        )
    return [ProcedurePrice(*row) for row in rows]
