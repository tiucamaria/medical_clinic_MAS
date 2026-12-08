# Agent architecture comparison

Run the deterministic comparison from the `medical_clinic` directory:

```powershell
python -m benchmarks.compare_agents
```

The runner exercises the existing multi-agent orchestrator and single-agent
entry point with the same five scenarios: medical information, billing,
availability, booking, and emergency handling. Ollama, PostgreSQL, and RAG
responses are mocked, so this is a functional flow/tool-use comparison, not a
measurement of real-model answer quality or production latency.

Generated files are written to `medical_clinic/benchmark_results/`:

- `agent_comparison.csv` — one row per scenario and architecture, including
  expected-response checks, elapsed mocked execution time, and call counts.
- `summary.json` — results and the test limitations.
- `service_calls.svg` — RAG/PostgreSQL calls by scenario.
- `scenario_checks.svg` — passed deterministic checks by architecture.

Run the focused automated tests with:

```powershell
python -m unittest tests.test_agent_comparison
```

## Live latency comparison

To compare wall-clock response latency and LLM-judge scores using the configured
Ollama model, PostgreSQL database, and ChromaDB collection, run from
`medical_clinic`:

```powershell
python -m benchmarks.time_comparison --runs 3 --warmups 1
```

The benchmark runs the same seven golden questions through both architectures:
blood-test preparation, MRI preparation, a database-backed price, a
database-backed appointment slot, booking follow-up, cancellation follow-up,
and emergency guidance. Booking and cancellation writes are explicitly blocked.
Blocked write attempts are recorded as incomplete runs rather than crashing the
benchmark; invalid structured model responses are also recorded as incomplete.
These samples are not judged or included in latency medians. Progress is printed
after each question's measurements and judging. Architecture order is alternated
between runs and warm-ups are excluded.

Each result contains the full assistant response, `elapsed_ms` for the complete
request from application entry through response completion, and an LLM-judge
score from 1 to 5 with a short rationale. Judging runs after all response
timings are captured; its separate `judge_elapsed_ms` is not included in
`elapsed_ms`. The judge sees the question, reference, rubric, and response, but
not the architecture name. The judge model defaults to the configured Ollama
model and can be selected independently:

```powershell
python -m benchmarks.time_comparison --runs 3 --warmups 1 --judge-model gemma4:latest
```

Current prices and appointment slots are read once before the timed runs to
provide references; these setup reads are not included in response latency.
Results are saved as `live_timing.csv`, `live_timing_summary.json`, and
`live_timing.svg` in `medical_clinic/benchmark_results/`. The JSON and CSV keep
per-response times and judge details; the summary also reports per-scenario
median latency and mean judge scores. Repeat under similar system load for a
more reliable comparison. Fallback responses are retained and judged but
excluded from latency medians. These measurements are model-, database-, and
machine-dependent; LLM-judge scores are estimates, not clinical validation.

The runner requires a working local Ollama model, database, and populated RAG
collection. Focused tests for the summary, golden questions, and judge
validation can be run from `medical_clinic`:

```powershell
python -m unittest tests.test_agent_timing
```
