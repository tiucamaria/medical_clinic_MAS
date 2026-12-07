from dataclasses import dataclass
from datetime import datetime

import streamlit as st
from psycopg import Error as PsycopgError

from agents.orchestrator import handle_request
from database.connection import check_database_connection
from flow_trace import FlowEvent, FlowTrace, format_trace_value

_MAX_RETAINED_TRACES = 20


@dataclass
class TraceRun:
    started_at: datetime
    request: str
    trace: FlowTrace
    response: str = ""
    error: str = ""

    @property
    def id(self) -> str:
        return self.trace.id


class FlowDashboard:
    def run(self) -> None:
        st.title("Medical Clinic Assistant")
        st.caption(
            "Ask about appointments, medical information, or billing. "
            "If you may be experiencing a medical emergency, contact local "
            "emergency services."
        )
        st.warning(
            "Request traces can include patient messages, prompts, and database "
            "values. Use this app only in a trusted environment."
        )

        if "messages" not in st.session_state:
            st.session_state.messages = [
                {
                    "role": "assistant",
                    "content": "Hello! How can I help you today?",
                }
            ]
        if "flow_traces" not in st.session_state:
            st.session_state.flow_traces = []

        conversation_tab, trace_tab = st.tabs(["Conversation", "Request trace"])
        with conversation_tab:
            self._render_conversation()

        with trace_tab:
            self._render_trace_history(st.session_state.flow_traces)

    @staticmethod
    def _render_conversation() -> None:
        messages_box = st.container(height=500, border=True)
        with messages_box:
            for message in st.session_state.messages:
                with st.chat_message(message["role"]):
                    st.markdown(message["content"])

        prompt = st.chat_input("Ask a question or describe what you need")
        if not prompt:
            return

        st.session_state.messages.append({"role": "user", "content": prompt})
        trace = FlowTrace(prompt)
        run = TraceRun(trace.started_at, prompt, trace)

        with messages_box:
            with st.chat_message("user"):
                st.markdown(prompt)

            with st.chat_message("assistant"):
                with st.spinner("Thinking..."):
                    try:
                        response = handle_request(
                            prompt,
                            conversation_history=st.session_state.messages[-10:],
                            trace=trace,
                        )
                    except Exception as error:
                        run.error = f"{type(error).__name__}: {error}"
                        st.error("The request failed; see its trace for details.")
                        st.exception(error)
                    else:
                        run.response = response
                        st.markdown(response)
                        st.session_state.messages.append(
                            {"role": "assistant", "content": response}
                        )

        st.session_state.flow_traces.insert(0, run)
        del st.session_state.flow_traces[_MAX_RETAINED_TRACES:]

    @staticmethod
    def _render_trace_history(runs: list[TraceRun]) -> None:
        if not runs:
            st.info("Send a message in the Conversation tab to create a trace.")
            return

        selected_id = st.selectbox(
            "Request",
            options=[run.id for run in runs],
            format_func=lambda run_id: next(
                (
                    f"{run.started_at.strftime('%H:%M:%S')} - {run.request}"
                    for run in runs
                    if run.id == run_id
                ),
                run_id,
            ),
        )
        selected_run = next(run for run in runs if run.id == selected_id)
        events: list[FlowEvent] = selected_run.trace.events
        tool_count = sum(event.kind == "tool" for event in events)
        failed_count = sum(event.status == "failed" for event in events)
        event_column, tool_column, failure_column = st.columns(3)
        event_column.metric("Events", len(events))
        tool_column.metric("Tool calls", tool_count)
        failure_column.metric("Failures", failed_count)

        if selected_run.error:
            st.error(f"Request failed: {selected_run.error}")
        elif selected_run.response:
            st.markdown("**Final response**")
            st.write(selected_run.response)

        for event in events:
            status = "FAILED" if event.status == "failed" else "OK"
            title = (
                f"{event.sequence}. {status} {event.name} "
                f"({event.duration_ms:.2f} ms)"
            )
            with st.expander(title):
                st.caption(f"Type: {event.kind} | Status: {event.status}")
                st.markdown("**Input**")
                st.code(event.input)
                if event.output:
                    st.markdown("**Output**")
                    st.code(format_trace_value(event.output))
                if event.error:
                    st.error(event.error)

st.set_page_config(
    page_title="Medical Clinic Assistant",
)


@st.cache_data(ttl=60, show_spinner=False)
def verify_database_connection() -> bool:
    check_database_connection()
    return True


try:
    verify_database_connection()
except (RuntimeError, PsycopgError) as error:
    st.error(f"Unable to connect to the clinic database: {error}")
    st.stop()

FlowDashboard().run()
