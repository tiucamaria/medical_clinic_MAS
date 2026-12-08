import argparse
import csv
import html
import json
import statistics
import time
from pathlib import Path
from unittest.mock import patch

from agents.config import MODEL
from services.appointment_service import get_available_slots
from services.procedure_price_service import get_procedure_prices

from .golden_questions import build_golden_questions
from .llm_judge import judge_response


_ARCHITECTURES = ("multi_agent", "single_agent")


class BenchmarkWriteBlocked(RuntimeError):
    def __init__(self, operation: str) -> None:
        self.operation = operation
        super().__init__(
            f"The benchmark blocked an attempted {operation} write."
        )


def _mean_judge_score(
    rows: list[dict],
    architecture: str,
    scenario: str | None = None,
) -> float | None:
    scores = [
        row["judge_score"]
        for row in rows
        if row["architecture"] == architecture
        and (scenario is None or row["scenario"] == scenario)
        and isinstance(row.get("judge_score"), (int, float))
        and not isinstance(row["judge_score"], bool)
    ]
    return statistics.mean(scores) if scores else None


def summarize_timings(rows: list[dict]) -> dict:
    by_scenario = {}
    for scenario in dict.fromkeys(row["scenario"] for row in rows):
        medians = {}
        sample_counts = {}
        for architecture in _ARCHITECTURES:
            valid_rows = [
                row
                for row in rows
                if row["scenario"] == scenario
                and row["architecture"] == architecture
                and row.get("response_ok", True)
            ]
            sample_counts[architecture] = len(valid_rows)
            medians[architecture] = (
                statistics.median(row["elapsed_ms"] for row in valid_rows)
                if valid_rows
                else None
            )
        both_have_samples = all(value is not None for value in medians.values())
        by_scenario[scenario] = {
            "median_ms": medians,
            "valid_samples": sample_counts,
            "faster": min(medians, key=medians.get) if both_have_samples else None,
            "mean_judge_score": {
                architecture: _mean_judge_score(rows, architecture, scenario)
                for architecture in _ARCHITECTURES
            },
        }

    comparable_scenarios = [
        result
        for result in by_scenario.values()
        if all(value is not None for value in result["median_ms"].values())
    ]
    overall_medians = {
        architecture: statistics.median(
            scenario_result["median_ms"][architecture]
            for scenario_result in comparable_scenarios
        )
        for architecture in _ARCHITECTURES
    } if comparable_scenarios else {architecture: None for architecture in _ARCHITECTURES}
    overall_faster = (
        min(overall_medians, key=overall_medians.get)
        if comparable_scenarios
        else None
    )
    return {
        "scenario_results": by_scenario,
        "median_of_scenario_medians_ms": overall_medians,
        "comparable_scenarios": len(comparable_scenarios),
        "overall_faster": overall_faster,
        "mean_judge_score": {
            architecture: _mean_judge_score(rows, architecture)
            for architecture in _ARCHITECTURES
        },
    }


def _write_timing_chart(summary: dict, output_path: Path) -> None:
    scenarios = list(summary["scenario_results"])
    medians = summary["scenario_results"]
    valid_medians = [
        value
        for result in medians.values()
        for value in result["median_ms"].values()
        if value is not None
    ]
    max_value = max(valid_medians, default=1) or 1
    width, height = 900, 140 + 82 * len(scenarios)
    left, top, chart_width = 250, 96, 540
    colors = {"multi_agent": "#2563eb", "single_agent": "#f97316"}
    elements = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="32" y="38" font-family="Arial" font-size="22" font-weight="bold">Live request latency by scenario</text>',
        '<text x="32" y="62" font-family="Arial" font-size="12" fill="#555">Median of valid responses; lower is faster. Ollama and PostgreSQL are live.</text>',
    ]
    for index, scenario in enumerate(scenarios):
        y = top + index * 82
        elements.append(
            f'<text x="{left - 12}" y="{y + 27}" text-anchor="end" font-family="Arial" font-size="13">{html.escape(scenario.replace("_", " "))}</text>'
        )
        for offset, architecture in enumerate(_ARCHITECTURES):
            elapsed = medians[scenario]["median_ms"][architecture]
            bar_y = y + offset * 23
            sample_count = medians[scenario]["valid_samples"][architecture]
            if elapsed is None:
                elements.append(
                    f'<text x="{left}" y="{bar_y + 13}" font-family="Arial" font-size="12">no valid responses</text>'
                )
            else:
                bar_width = chart_width * elapsed / max_value
                elements.extend(
                    [
                        f'<rect x="{left}" y="{bar_y}" width="{bar_width:.1f}" height="16" rx="3" fill="{colors[architecture]}"/>',
                        f'<text x="{left + bar_width + 7:.1f}" y="{bar_y + 13}" font-family="Arial" font-size="12">{elapsed:.0f} ms (n={sample_count})</text>',
                    ]
                )
    legend_y = top + len(scenarios) * 82 + 10
    for index, architecture in enumerate(_ARCHITECTURES):
        x = left + index * 190
        elements.append(
            f'<rect x="{x}" y="{legend_y}" width="14" height="14" fill="{colors[architecture]}"/>'
        )
        elements.append(
            f'<text x="{x + 20}" y="{legend_y + 12}" font-family="Arial" font-size="13">{architecture.replace("_", " ")}</text>'
        )
    elements.append("</svg>")
    output_path.write_text("\n".join(elements), encoding="utf-8")


def run_timing_comparison(
    runs: int = 3,
    warmups: int = 1,
    output_dir: Path | None = None,
    judge_model: str = MODEL,
) -> tuple[list[dict], dict]:
    if runs < 1:
        raise ValueError("runs must be at least 1")
    if warmups < 0:
        raise ValueError("warmups must not be negative")

    import ollama

    from agents.orchestrator import UNROUTED_RESPONSE, handle_request
    from agents.result import InvalidAgentResponse
    from agents.scheduling import _INVALID_RESPONSE as SCHEDULING_FAILURE
    from agents.single_agent import (
        _INVALID_RESPONSE as SINGLE_AGENT_FAILURE,
        handle_single_agent_request,
    )

    output_dir = output_dir or Path(__file__).resolve().parents[1] / "benchmark_results"
    output_dir.mkdir(parents=True, exist_ok=True)
    questions = build_golden_questions(
        get_procedure_prices(),
        get_available_slots(),
    )
    flows = {
        "multi_agent": handle_request,
        "single_agent": handle_single_agent_request,
    }

    def block_write(operation: str):
        def blocked(*_args, **_kwargs):
            raise BenchmarkWriteBlocked(operation)

        return blocked

    rows = []
    with (
        patch(
            "agents.scheduling.book_appointment",
            side_effect=block_write("booking"),
        ),
        patch(
            "agents.scheduling.cancel_appointment",
            side_effect=block_write("cancellation"),
        ),
        patch(
            "agents.single_agent.book_appointment",
            side_effect=block_write("booking"),
        ),
        patch(
            "agents.single_agent.cancel_appointment",
            side_effect=block_write("cancellation"),
        ),
    ):
        for scenario_index, question in enumerate(questions):
            for architecture in _ARCHITECTURES:
                for _ in range(warmups):
                    try:
                        flows[architecture](question.prompt)
                    except BenchmarkWriteBlocked as error:
                        print(
                            f"Warm-up write blocked for {architecture}/"
                            f"{question.question_id}: {error.operation}; "
                            "no changes made.",
                            flush=True,
                        )
                    except InvalidAgentResponse as error:
                        print(
                            f"Warm-up response invalid for {architecture}/"
                            f"{question.question_id}: {error}",
                            flush=True,
                        )

            for run_index in range(runs):
                order = list(_ARCHITECTURES)
                if (scenario_index + run_index) % 2:
                    order.reverse()
                for architecture in order:
                    with patch("ollama.chat", wraps=ollama.chat) as model_call:
                        started = time.perf_counter()
                        response_complete = True
                        blocked_write = None
                        failure_reason = None
                        try:
                            response = flows[architecture](question.prompt)
                        except BenchmarkWriteBlocked as error:
                            response = ""
                            response_complete = False
                            blocked_write = error.operation
                            failure_reason = str(error)
                        except InvalidAgentResponse as error:
                            response = ""
                            response_complete = False
                            failure_reason = str(error)
                        elapsed_ms = (time.perf_counter() - started) * 1000
                    if response_complete and not response.strip():
                        raise RuntimeError(
                            f"{architecture} returned an empty response for "
                            f"{question.question_id}."
                        )
                    response_ok = response_complete and response not in {
                        SCHEDULING_FAILURE,
                        SINGLE_AGENT_FAILURE,
                        UNROUTED_RESPONSE,
                    }
                    rows.append(
                        {
                            "scenario": question.question_id,
                            "question": question.prompt,
                            "reference": question.reference,
                            "rubric": question.rubric,
                            "architecture": architecture,
                            "run": run_index + 1,
                            "elapsed_ms": round(elapsed_ms, 2),
                            "ollama_calls": model_call.call_count,
                            "response": response,
                            "response_complete": response_complete,
                            "response_ok": response_ok,
                            "blocked_write": blocked_write,
                            "failure_reason": failure_reason,
                            "_question": question,
                        }
                    )
            print(
                f"Measured golden question {scenario_index + 1}/{len(questions)}: "
                f"{question.question_id}",
                flush=True,
            )

    for question_index, question in enumerate(questions, start=1):
        question_rows = [
            row for row in rows if row["scenario"] == question.question_id
        ]
        for row in question_rows:
            row.pop("_question")
            if row["response_complete"]:
                row.update(judge_response(question, row["response"], judge_model))
            else:
                row["judge_score"] = None
                if row["blocked_write"]:
                    row["judge_description"] = (
                        "Not judged: the benchmark blocked an attempted "
                        f"{row['blocked_write']} write before the assistant returned."
                    )
                else:
                    row["judge_description"] = (
                        "Not judged: the agent returned invalid structured "
                        f"output ({row['failure_reason']})."
                    )
                row["judge_elapsed_ms"] = 0.0
            row["judge_model"] = judge_model
        print(
            f"Scored golden question {question_index}/{len(questions)}: "
            f"{question.question_id}",
            flush=True,
        )

    summary = summarize_timings(rows)
    summary["note"] = (
        "Live Ollama, PostgreSQL, and RAG calls. Writes are blocked. "
        "elapsed_ms measures each full application response, including routing "
        "and service retrieval, but excludes warm-ups and LLM judging. Reference "
        "prices and slots are sampled before timing begins. One warm-up per "
        "architecture/question is excluded. Blocked writes are reported as "
        "incomplete and excluded from latency medians and LLM judging. "
        "Fallback/error responses are reported but excluded from latency medians."
    )
    summary["runs_per_scenario"] = runs
    summary["warmups_per_architecture_scenario"] = warmups
    summary["judge_model"] = judge_model
    summary["results"] = rows

    with (output_dir / "live_timing.csv").open(
        "w",
        newline="",
        encoding="utf-8",
    ) as result_file:
        writer = csv.DictWriter(result_file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (output_dir / "live_timing_summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )
    _write_timing_chart(summary, output_dir / "live_timing.svg")
    return rows, summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Measure live multi-agent and single-agent request latency."
    )
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "benchmark_results",
    )
    parser.add_argument(
        "--judge-model",
        default=MODEL,
        help="Ollama model used to score and describe each response.",
    )
    args = parser.parse_args()
    _rows, summary = run_timing_comparison(
        runs=args.runs,
        warmups=args.warmups,
        output_dir=args.output_dir,
        judge_model=args.judge_model,
    )

    print("Median response time of per-scenario medians:")
    for architecture, elapsed in summary["median_of_scenario_medians_ms"].items():
        value = f"{elapsed:.0f} ms" if elapsed is not None else "n/a"
        print(f"  {architecture}: {value}")
    print(f"Faster overall: {summary['overall_faster']}")
    print("Mean LLM-judge scores:")
    for architecture, score in summary["mean_judge_score"].items():
        value = f"{score:.2f}/5" if score is not None else "n/a"
        print(f"  {architecture}: {value}")
    print(f"Reports written to: {args.output_dir.resolve()}")


if __name__ == "__main__":
    main()
