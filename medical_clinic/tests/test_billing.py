import sys
import unittest
from decimal import Decimal
from types import ModuleType
from unittest.mock import Mock, patch

rag_stub = ModuleType("rag")
rag_stub.retrieve_context = Mock(return_value="")
sys.modules.setdefault("rag", rag_stub)

from agents.billing import billing_agent  # noqa: E402
from services.procedure_price_service import (  # noqa: E402
    ProcedurePrice,
    get_procedure_prices,
)


class ProcedurePriceServiceTests(unittest.TestCase):
    def test_reads_all_procedure_prices_from_database(self) -> None:
        rows = [
            ("Cardiologie", "Electrocardiogramă (EKG)", Decimal("100.00"), "RON"),
            ("Dermatologie", "Dermatoscopie", Decimal("150.00"), "RON"),
        ]
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        connection.execute.return_value.fetchall.return_value = rows

        with patch(
            "services.procedure_price_service.connect_to_database",
            return_value=connection,
        ):
            result = get_procedure_prices()

        self.assertEqual(
            result,
            [
                ProcedurePrice(*rows[0]),
                ProcedurePrice(*rows[1]),
            ],
        )
        self.assertIn("FROM procedure_prices", connection.execute.call_args.args[0])


class BillingAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.records = [
            ProcedurePrice(
                "Cardiologie",
                "Electrocardiogramă (EKG)",
                Decimal("100.00"),
                "RON",
            ),
            ProcedurePrice(
                "Dermatologie",
                "Consultație dermatologică",
                Decimal("220.00"),
                "RON",
            ),
            ProcedurePrice(
                "Dermatologie",
                "Control dermatologic",
                Decimal("120.00"),
                "RON",
            ),
        ]
        self.database_patch = patch(
            "agents.billing.get_procedure_prices",
            return_value=self.records,
        )
        self.database_patch.start()
        self.addCleanup(self.database_patch.stop)
        self.model_patch = patch(
            "agents.billing.ollama.chat",
            return_value={"message": {"content": "Grounded billing answer."}},
        )
        self.model = self.model_patch.start()
        self.addCleanup(self.model_patch.stop)

    def test_single_procedure_context_is_sent_to_the_llm(self) -> None:
        response = billing_agent("How much is an EKG?")

        self.assertEqual(response, "Grounded billing answer.")
        prompt = self.model.call_args.kwargs["messages"][0]["content"]
        self.assertIn("Electrocardiogramă (EKG)", prompt)
        self.assertIn("100.00 RON", prompt)
        self.assertIn("ONLY the procedure price records", prompt)

    def test_multiple_specialty_procedures_are_sent_to_the_llm(self) -> None:
        billing_agent("List all dermatology services and their prices.")

        prompt = self.model.call_args.kwargs["messages"][0]["content"]
        self.assertIn("Consultație dermatologică", prompt)
        self.assertIn("220.00 RON", prompt)
        self.assertIn("Control dermatologic", prompt)
        self.assertIn("120.00 RON", prompt)
        self.assertIn("without listing unrelated procedures", prompt)

    def test_database_errors_are_not_silently_treated_as_missing_data(self) -> None:
        with patch(
            "agents.billing.get_procedure_prices",
            side_effect=RuntimeError("database unavailable"),
        ):
            with self.assertRaisesRegex(RuntimeError, "database unavailable"):
                billing_agent("How much is an EKG?")

        self.model.assert_not_called()


if __name__ == "__main__":
    unittest.main()
