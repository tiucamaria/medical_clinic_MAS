import json
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Iterator, TypeVar

T = TypeVar("T")


def _format_value(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)
    except (TypeError, ValueError):
        return str(value)


def format_trace_value(value: Any) -> str:
    return _format_value(value)


@dataclass
class FlowEvent:
    sequence: int
    kind: str
    name: str
    input: str
    output: Any = ""
    status: str = "running"
    started_at: str = ""
    duration_ms: float = 0
    error: str = ""
    _started: float = 0


class FlowTrace:
    def __init__(self, request: str) -> None:
        self.id = uuid.uuid4().hex[:8]
        self.started_at = datetime.now().astimezone()
        self.events: list[FlowEvent] = []
        with self.track("request", "User input", request) as event:
            event.output = _format_value(request)

    @contextmanager
    def track(self, kind: str, name: str, input_data: Any) -> Iterator[FlowEvent]:
        event = FlowEvent(
            sequence=len(self.events) + 1,
            kind=kind,
            name=name,
            input=_format_value(input_data),
            started_at=datetime.now().astimezone().isoformat(timespec="seconds"),
            _started=time.perf_counter(),
        )
        self.events.append(event)
        try:
            yield event
        except Exception as error:
            event.status = "failed"
            event.error = f"{type(error).__name__}: {error}"
            raise
        else:
            event.status = "completed"
        finally:
            event.duration_ms = round(
                (time.perf_counter() - event._started) * 1000,
                2,
            )


def traced_call(
    trace: FlowTrace | None,
    name: str,
    input_data: Any,
    operation: Callable[[], T],
    *,
    summarize: Callable[[T], Any] | None = None,
) -> T:
    if trace is None:
        return operation()

    with trace.track("tool", name, input_data) as event:
        result = operation()
        event.output = _format_value(summarize(result) if summarize else result)
    return result
