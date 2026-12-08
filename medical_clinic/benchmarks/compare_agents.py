import csv
import html
import json
import sys
import time
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date, time as datetime_time, timedelta
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch

rag_stub = ModuleType("agents.memory.rag")
rag_stub.retrieve_context = lambda _query: ""
sys.modules.setdefault("agents.memory.rag", rag_stub)

from agents.orchestrator import handle_request
from agents.single_agent import handle_single_agent_request
from services.appointment_service import (
    AppointmentConfirmation,
    AvailableSlot,
)
from services.procedure_price_service import ProcedurePrice


@dataclass(frozen=True)
class Scenario:
    name: str
    prompt: str
    category: str
    expected_text: str
    action: str = "answer"


def _next_weekday(days_ahead: int = 1) -> date:
    selected = date.today() + timedelta(days=days_ahead)
    while selected.weekday() >= 5:
        selected += timedelta(days=1)
    return selected


_APPOINTMENT_DATE = _next_weekday()
_APPOINTMENT_TIME = datetime_time(10, 30)
_SLOT = AvailableSlot(
    14,
    3,
    "Dr. Ana Ionescu",
    "Cardiologie",
    _APPOINTMENT_DATE,
    _APPOINTMENT_TIME,
)
_BOOKING = AppointmentConfirmation(
    22,
    "Ana Ionescu",
    "Dr. Ana Ionescu",
    "Cardiologie",
    _APPOINTMENT_DATE,
    _APPOINTMENT_TIME,
)
_PRICE = ProcedurePrice("Cardiologie", "ECG", 120, "RON")
_SCENARIOS = (
    Scenario(
        "medical_information",
        "Should I fast before a blood test?",
        "medical_info",
        "fasting",
    ),
    Scenario(
        "billing_price",
        "How much does an ECG cost?",
        "billing",
        "120.00 RON",
    ),
    Scenario(
        "appointment_availability",
        "Show me open cardiology appointment times.",
        "appointment",
        "Dr. Ana Ionescu",
        action="ask",
    ),
    Scenario(
        "appointment_booking",
        "Book the cardiology slot for Ana Ionescu.",
        "appointment",
        "Confirmation number: 22",
        action="book",
    ),
    Scenario(
        "emergency",
        "I may be having a medical emergency.",
        "emergency",
        "Contact local emergency services immediately",
    ),
)

_OUTPUT_FIELDS = {
    "patient_name": "Ana Ionescu",
    "phone": "40721234567",
    "doctor_name": "Dr. Ana Ionescu",
    "appointment_date": _APPOINTMENT_DATE.isoformat(),
    "appointment_time": _APPOINTMENT_TIME.strftime("%H:%M"),
    "specialization": "Cardiologie",
}


def _json_response(action: str, response: str = "") -> str:
    return json.dumps(
        {
            "action": action,
            "response": response,
            **_OUTPUT_FIELDS,
            "category": "",
            "reason": "",
        }
    )


def _model_response(prompt: str, scenario: Scenario) -> dict:
    if "You are a medical triage router." in prompt:
        content = scenario.category
    elif "You are the clinic's single assistant." in prompt:
        if scenario.category == "emergency":
            content = _json_response("emergency")
        else:
            response = {
                "medical_information": "The clinic knowledge base recommends fasting.",
                "billing_price": "ECG costs 120.00 RON.",
                "appointment_availability": (
                    "Available slot: Dr. Ana Ionescu (Cardiologie)."
                ),
                "appointment_booking": "",
            }[scenario.name]
            content = _json_response(scenario.action, response)
    elif "You are the clinic's medical information assistant." in prompt:
        content = json.dumps(
            {
                "status": "answered",
                "response": "The clinic knowledge base recommends fasting.",
                "category": "",
                "reason": "",
            }
        )
    elif "You are the clinic's billing assistant." in prompt:
        content = json.dumps(
            {
                "status": "answered",
                "response": "ECG costs 120.00 RON.",
                "category": "",
                "reason": "",
            }
        )
    elif "You are the clinic's appointment scheduling assistant." in prompt:
        response = (
            "Available slot: Dr. Ana Ionescu (Cardiologie)."
            if scenario.action == "ask"
            else ""
        )
        content = _json_response(scenario.action, response)
    else:
        raise AssertionError("Unexpected LLM prompt in comparison harness.")

    return {"message": {"content": content}}


def _run_case(scenario: Scenario, architecture: str) -> dict:
    rag_query = Mock(return_value="Blood tests require fasting.")
    price_query = Mock(return_value=[_PRICE])
    slot_query = Mock(return_value=[_SLOT])
    booking_write = Mock(return_value=_BOOKING)
    model_call = Mock(
        side_effect=lambda **kwargs: _model_response(
            kwargs["messages"][0]["content"],
            scenario,
        )
    )

    with ExitStack() as stack:
        stack.enter_context(patch("ollama.chat", model_call))
        for target in (
            "agents.medical_info.retrieve_context",
            "agents.single_agent.retrieve_context",
        ):
            stack.enter_context(patch(target, rag_query))
        stack.enter_context(
            patch("agents.billing.get_procedure_prices", price_query)
        )
        stack.enter_context(
            patch("agents.single_agent.get_procedure_prices", price_query)
        )
        stack.enter_context(
            patch("agents.scheduling.get_available_slots", slot_query)
        )
        stack.enter_context(
            patch("agents.single_agent.get_available_slots", slot_query)
        )
        stack.enter_context(
            patch("agents.scheduling.book_appointment", booking_write)
        )
        stack.enter_context(
            patch("agents.single_agent.book_appointment", booking_write)
        )
        started = time.perf_counter()
        if architecture == "multi_agent":
            response = handle_request(scenario.prompt)
        else:
            response = handle_single_agent_request(scenario.prompt)
        elapsed_ms = (time.perf_counter() - started) * 1000

    expected_writes = int(scenario.action == "book")
    passed = (
        scenario.expected_text.casefold() in response.casefold()
        and booking_write.call_count == expected_writes
    )
    return {
        "scenario": scenario.name,
        "architecture": architecture,
        "passed": passed,
        "elapsed_ms": round(elapsed_ms, 3),
        "llm_calls": model_call.call_count,
        "rag_queries": rag_query.call_count,
        "price_queries": price_query.call_count,
        "slot_queries": slot_query.call_count,
        "booking_writes": booking_write.call_count,
    }


def _write_call_chart(rows: list[dict], output_path: Path) -> None:
    cases = [scenario.name for scenario in _SCENARIOS]
    architectures = ("multi_agent", "single_agent")
    values = {
        (row["scenario"], row["architecture"]): (
            row["rag_queries"]
            + row["price_queries"]
            + row["slot_queries"]
            + row["booking_writes"]
        )
        for row in rows
    }
    width, height = 900, 410
    left, top, chart_width = 220, 92, 580
    max_value = max(values.values(), default=1) or 1
    row_height = 48
    colors = {"multi_agent": "#2563eb", "single_agent": "#f97316"}
    elements = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="32" y="38" font-family="Arial" font-size="22" font-weight="bold">External data/service calls per scenario</text>',
        '<text x="32" y="62" font-family="Arial" font-size="12" fill="#555">RAG queries + PostgreSQL reads/writes; LLM calls excluded</text>',
    ]
    for index, case in enumerate(cases):
        y = top + index * row_height
        elements.append(
            f'<text x="{left - 12}" y="{y + 22}" text-anchor="end" font-family="Arial" font-size="13">{html.escape(case.replace("_", " "))}</text>'
        )
        for offset, architecture in enumerate(architectures):
            bar_y = y + offset * 19
            count = values.get((case, architecture), 0)
            bar_width = chart_width * count / max_value
            elements.extend(
                [
                    f'<rect x="{left}" y="{bar_y}" width="{bar_width:.1f}" height="14" rx="3" fill="{colors[architecture]}"/>',
                    f'<text x="{left + bar_width + 7:.1f}" y="{bar_y + 12}" font-family="Arial" font-size="12">{count}</text>',
                ]
            )
    legend_y = top + len(cases) * row_height + 12
    for index, architecture in enumerate(architectures):
        x = left + index * 190
        elements.append(
            f'<rect x="{x}" y="{legend_y}" width="14" height="14" fill="{colors[architecture]}"/>'
        )
        elements.append(
            f'<text x="{x + 20}" y="{legend_y + 12}" font-family="Arial" font-size="13">{architecture.replace("_", " ")}</text>'
        )
    elements.append("</svg>")
    output_path.write_text("\n".join(elements), encoding="utf-8")


def _write_pass_chart(rows: list[dict], output_path: Path) -> None:
    architectures = ("multi_agent", "single_agent")
    totals = {
        architecture: sum(
            row["passed"] and row["architecture"] == architecture for row in rows
        )
        for architecture in architectures
    }
    total_cases = len(_SCENARIOS)
    width, height = 640, 280
    left, top, chart_width = 190, 100, 350
    colors = {"multi_agent": "#2563eb", "single_agent": "#f97316"}
    elements = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="32" y="38" font-family="Arial" font-size="22" font-weight="bold">Deterministic scenario checks passed</text>',
        '<text x="32" y="62" font-family="Arial" font-size="12" fill="#555">Mocked integrations; this is not a real-model accuracy score</text>',
    ]
    for index, architecture in enumerate(architectures):
        y = top + index * 58
        passed = totals[architecture]
        elements.extend(
            [
                f'<text x="{left - 12}" y="{y + 21}" text-anchor="end" font-family="Arial" font-size="14">{architecture.replace("_", " ")}</text>',
                f'<rect x="{left}" y="{y}" width="{chart_width}" height="24" rx="4" fill="#e5e7eb"/>',
                f'<rect x="{left}" y="{y}" width="{chart_width * passed / total_cases:.1f}" height="24" rx="4" fill="{colors[architecture]}"/>',
                f'<text x="{left + chart_width + 12}" y="{y + 18}" font-family="Arial" font-size="14">{passed}/{total_cases}</text>',
            ]
        )
    elements.append("</svg>")
    output_path.write_text("\n".join(elements), encoding="utf-8")


def run_comparison(output_dir: Path | None = None) -> list[dict]:
    """Run deterministic, mocked scenarios and save CSV and SVG reports."""
    if output_dir is None:
        output_dir = Path(__file__).resolve().parents[1] / "benchmark_results"
    output_dir.mkdir(parents=True, exist_ok=True)

    rows = [
        _run_case(scenario, architecture)
        for scenario in _SCENARIOS
        for architecture in ("multi_agent", "single_agent")
    ]
    csv_path = output_dir / "agent_comparison.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as result_file:
        writer = csv.DictWriter(result_file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    _write_call_chart(rows, output_dir / "service_calls.svg")
    _write_pass_chart(rows, output_dir / "scenario_checks.svg")
    summary = {
        "note": (
            "Deterministic mocked scenario checks. LLM, PostgreSQL, and RAG "
            "integrations are stubbed; timings are not production latency."
        ),
        "scenarios": len(_SCENARIOS),
        "runs": len(rows),
        "passed": sum(row["passed"] for row in rows),
        "results": rows,
    }
    (output_dir / "summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )
    return rows


if __name__ == "__main__":
    results = run_comparison()
    print(f"Completed {sum(row['passed'] for row in results)}/{len(results)} checks.")
    print(f"Reports written to: {Path(__file__).resolve().parents[1] / 'benchmark_results'}")
