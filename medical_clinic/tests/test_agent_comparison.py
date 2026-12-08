import csv
import tempfile
import unittest
from pathlib import Path

from benchmarks.compare_agents import run_comparison


class AgentComparisonTests(unittest.TestCase):
    def test_both_architectures_pass_the_same_scenarios_and_write_reports(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_dir = Path(temporary_directory)
            rows = run_comparison(output_dir)

            self.assertEqual(len(rows), 10)
            self.assertTrue(all(row["passed"] for row in rows))
            self.assertEqual(
                {row["architecture"] for row in rows},
                {"multi_agent", "single_agent"},
            )
            self.assertEqual(
                {row["scenario"] for row in rows},
                {
                    "medical_information",
                    "billing_price",
                    "appointment_availability",
                    "appointment_booking",
                    "emergency",
                },
            )

            with (output_dir / "agent_comparison.csv").open(
                newline="",
                encoding="utf-8",
            ) as result_file:
                report_rows = list(csv.DictReader(result_file))
            self.assertEqual(len(report_rows), 10)
            self.assertTrue((output_dir / "summary.json").is_file())
            self.assertTrue((output_dir / "service_calls.svg").is_file())
            self.assertTrue((output_dir / "scenario_checks.svg").is_file())

    def test_single_agent_eagerly_reads_services_even_for_emergency(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            rows = run_comparison(Path(temporary_directory))

        single_emergency = next(
            row
            for row in rows
            if row["architecture"] == "single_agent"
            and row["scenario"] == "emergency"
        )
        multi_emergency = next(
            row
            for row in rows
            if row["architecture"] == "multi_agent"
            and row["scenario"] == "emergency"
        )

        self.assertEqual(single_emergency["rag_queries"], 1)
        self.assertEqual(single_emergency["price_queries"], 1)
        self.assertEqual(single_emergency["slot_queries"], 1)
        self.assertEqual(multi_emergency["rag_queries"], 0)
        self.assertEqual(multi_emergency["price_queries"], 0)
        self.assertEqual(multi_emergency["slot_queries"], 0)

    def test_booking_writes_exactly_once_per_architecture(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            rows = run_comparison(Path(temporary_directory))

        bookings = [
            row
            for row in rows
            if row["scenario"] == "appointment_booking"
        ]
        self.assertEqual(len(bookings), 2)
        self.assertTrue(all(row["booking_writes"] == 1 for row in bookings))


if __name__ == "__main__":
    unittest.main()
