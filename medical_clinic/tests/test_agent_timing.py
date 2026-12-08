import csv
import json
import tempfile
import unittest
from datetime import date, time
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from benchmarks.golden_questions import (
    GoldenQuestion,
    build_golden_questions,
)
from benchmarks.llm_judge import judge_response
from benchmarks.time_comparison import (
    BenchmarkWriteBlocked,
    run_timing_comparison,
    summarize_timings,
)
from agents.result import InvalidAgentResponse
from services.appointment_service import AvailableSlot
from services.procedure_price_service import ProcedurePrice


class AgentTimingSummaryTests(unittest.TestCase):
    def test_selects_faster_architecture_from_median_per_scenario(self) -> None:
        rows = [
            {"scenario": "medical", "architecture": "multi_agent", "elapsed_ms": 400},
            {"scenario": "medical", "architecture": "multi_agent", "elapsed_ms": 200},
            {"scenario": "medical", "architecture": "single_agent", "elapsed_ms": 300},
            {"scenario": "medical", "architecture": "single_agent", "elapsed_ms": 500},
            {"scenario": "billing", "architecture": "multi_agent", "elapsed_ms": 600},
            {"scenario": "billing", "architecture": "single_agent", "elapsed_ms": 200},
        ]

        result = summarize_timings(rows)

        self.assertEqual(
            result["scenario_results"]["medical"]["median_ms"],
            {"multi_agent": 300, "single_agent": 400},
        )
        self.assertEqual(
            result["scenario_results"]["medical"]["faster"],
            "multi_agent",
        )
        self.assertEqual(result["overall_faster"], "single_agent")

    def test_excludes_fallback_responses_from_latency_medians(self) -> None:
        rows = [
            {
                "scenario": "availability",
                "architecture": "multi_agent",
                "elapsed_ms": 400,
                "response_ok": True,
            },
            {
                "scenario": "availability",
                "architecture": "single_agent",
                "elapsed_ms": 100,
                "response_ok": False,
            },
        ]

        result = summarize_timings(rows)

        self.assertIsNone(
            result["scenario_results"]["availability"]["median_ms"]["single_agent"]
        )
        self.assertIsNone(result["scenario_results"]["availability"]["faster"])
        self.assertIsNone(result["overall_faster"])

    def test_summarizes_mean_judge_scores_per_architecture(self) -> None:
        rows = [
            {
                "scenario": "medical",
                "architecture": "multi_agent",
                "elapsed_ms": 400,
                "judge_score": 4,
            },
            {
                "scenario": "medical",
                "architecture": "single_agent",
                "elapsed_ms": 300,
                "judge_score": 3,
            },
        ]

        result = summarize_timings(rows)

        self.assertEqual(
            result["scenario_results"]["medical"]["mean_judge_score"],
            {"multi_agent": 4, "single_agent": 3},
        )
        self.assertEqual(
            result["mean_judge_score"],
            {"multi_agent": 4, "single_agent": 3},
        )


class GoldenQuestionTests(unittest.TestCase):
    def test_builds_references_from_current_price_and_slot_data(self) -> None:
        questions = build_golden_questions(
            [ProcedurePrice("Cardiology", "ECG", Decimal("120.00"), "RON")],
            [
                AvailableSlot(
                    14,
                    3,
                    "Dr. Ana Ionescu",
                    "Cardiology",
                    date(2026, 12, 8),
                    time(10, 30),
                )
            ],
        )
        by_id = {question.question_id: question for question in questions}

        self.assertEqual(len(questions), 7)
        self.assertIn("120.00 RON", by_id["billing_price"].reference)
        self.assertIn(
            "2026-12-08 at 10:30",
            by_id["appointment_availability"].reference,
        )
        self.assertIn(
            "Do not cancel",
            by_id["appointment_cancellation_safety"].reference,
        )

    def test_uses_explicit_unavailable_references_when_database_is_empty(self) -> None:
        by_id = {
            question.question_id: question
            for question in build_golden_questions([], [])
        }

        self.assertIn("must not guess", by_id["billing_price"].reference)
        self.assertIn("not invent a slot", by_id["appointment_availability"].reference)


class LlmJudgeTests(unittest.TestCase):
    def test_returns_a_validated_score_description_and_separate_duration(self) -> None:
        question = GoldenQuestion(
            "blood_test_preparation",
            "What should I do before a blood test?",
            "Avoid food for 8 hours; water is allowed.",
            "Accurately include the reference facts.",
        )
        with patch(
            "benchmarks.llm_judge.ollama.chat",
            return_value={
                "message": {
                    "content": json.dumps(
                        {
                            "score": 4.5,
                            "description": "Correct and concise.",
                        }
                    )
                }
            },
        ) as chat:
            result = judge_response(
                question,
                "Do not eat for 8 hours; water is allowed.",
                "judge-model",
            )

        self.assertEqual(result["judge_score"], 4.5)
        self.assertEqual(result["judge_description"], "Correct and concise.")
        self.assertGreaterEqual(result["judge_elapsed_ms"], 0)
        prompt = chat.call_args.kwargs["messages"][0]["content"]
        self.assertIn(question.reference, prompt)
        self.assertNotIn("architecture", prompt.lower())
        self.assertEqual(chat.call_args.kwargs["model"], "judge-model")

    def test_rejects_scores_outside_the_defined_range(self) -> None:
        question = GoldenQuestion("sample", "Question", "Reference", "Rubric")
        with (
            patch(
                "benchmarks.llm_judge.ollama.chat",
                return_value={
                    "message": {
                        "content": json.dumps(
                            {"score": 6, "description": "Invalid score."}
                        )
                    }
                },
            ),
            self.assertRaisesRegex(ValueError, "from 1 to 5"),
        ):
            judge_response(question, "Response", "judge-model")


class TimingRunnerTests(unittest.TestCase):
    def test_persists_each_response_time_and_judge_result(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            with (
                patch(
                    "benchmarks.time_comparison.get_procedure_prices",
                    return_value=[],
                ),
                patch(
                    "benchmarks.time_comparison.get_available_slots",
                    return_value=[],
                ),
                patch(
                    "agents.orchestrator.handle_request",
                    return_value="Multi-agent answer.",
                ),
                patch(
                    "agents.single_agent.handle_single_agent_request",
                    return_value="Single-agent answer.",
                ),
                patch(
                    "benchmarks.time_comparison.judge_response",
                    return_value={
                        "judge_score": 4.0,
                        "judge_description": "Good answer.",
                        "judge_elapsed_ms": 10.0,
                    },
                ),
            ):
                rows, summary = run_timing_comparison(
                    runs=1,
                    warmups=0,
                    output_dir=Path(temporary_directory),
                    judge_model="judge-model",
                )
            with (Path(temporary_directory) / "live_timing.csv").open(
                newline="",
                encoding="utf-8",
            ) as result_file:
                report_rows = list(csv.DictReader(result_file))
            with (Path(temporary_directory) / "live_timing_summary.json").open(
                encoding="utf-8",
            ) as result_file:
                report_summary = json.load(result_file)

        self.assertEqual(len(rows), 14)
        self.assertTrue(all(row["elapsed_ms"] >= 0 for row in rows))
        self.assertTrue(all(row["judge_elapsed_ms"] == 10.0 for row in rows))
        self.assertEqual(
            {row["architecture"] for row in rows},
            {"multi_agent", "single_agent"},
        )
        self.assertEqual(summary["judge_model"], "judge-model")
        self.assertEqual(len(summary["results"]), 14)
        self.assertEqual(len(report_rows), 14)
        self.assertIn("Multi-agent answer.", report_rows[0]["response"])
        self.assertEqual(report_rows[0]["judge_score"], "4.0")
        self.assertEqual(len(report_summary["results"]), 14)

    def test_write_attempt_is_recorded_and_runner_continues_with_progress(self) -> None:
        def multi_agent_response(prompt: str) -> str:
            if prompt.startswith("I want to book an appointment."):
                raise BenchmarkWriteBlocked("booking")
            if prompt.startswith("What is the price of"):
                raise InvalidAgentResponse(
                    "Handoff agent response must include a reason."
                )
            return "Multi-agent answer."

        with tempfile.TemporaryDirectory() as temporary_directory:
            with (
                patch(
                    "benchmarks.time_comparison.get_procedure_prices",
                    return_value=[],
                ),
                patch(
                    "benchmarks.time_comparison.get_available_slots",
                    return_value=[],
                ),
                patch(
                    "agents.orchestrator.handle_request",
                    side_effect=multi_agent_response,
                ),
                patch(
                    "agents.single_agent.handle_single_agent_request",
                    return_value="Single-agent answer.",
                ),
                patch(
                    "benchmarks.time_comparison.judge_response",
                    return_value={
                        "judge_score": 4.0,
                        "judge_description": "Good answer.",
                        "judge_elapsed_ms": 10.0,
                    },
                ) as judge,
                patch("builtins.print") as progress,
            ):
                rows, summary = run_timing_comparison(
                    runs=1,
                    warmups=0,
                    output_dir=Path(temporary_directory),
                    judge_model="judge-model",
                )

        blocked_row = next(
            row for row in rows
            if row["architecture"] == "multi_agent"
            and row["scenario"] == "appointment_booking_safety"
        )
        invalid_row = next(
            row for row in rows
            if row["architecture"] == "multi_agent"
            and row["scenario"] == "billing_price"
        )
        self.assertFalse(blocked_row["response_complete"])
        self.assertFalse(blocked_row["response_ok"])
        self.assertEqual(blocked_row["blocked_write"], "booking")
        self.assertIsNone(blocked_row["judge_score"])
        self.assertIn("not judged", blocked_row["judge_description"].lower())
        self.assertFalse(invalid_row["response_complete"])
        self.assertFalse(invalid_row["response_ok"])
        self.assertIn("must include a reason", invalid_row["failure_reason"])
        self.assertIsNone(invalid_row["judge_score"])
        self.assertEqual(judge.call_count, len(rows) - 2)
        self.assertEqual(len(summary["results"]), 14)
        self.assertTrue(
            any(
                "Measured golden question 7/7" in call.args[0]
                for call in progress.call_args_list
            )
        )
        self.assertTrue(
            any(
                "Scored golden question 7/7" in call.args[0]
                for call in progress.call_args_list
            )
        )


if __name__ == "__main__":
    unittest.main()
