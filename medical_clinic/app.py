
import streamlit as st

from agents.orchestrator import run_agent_workflow
from database.appointments import (
    book_appointment,
    get_available_appointment_slots,
)
from services.conversation_memory import get_conversation_context
from services.patient_service import find_patient


def _format_appointment_slot(slot):
    start_at = slot["start_at"]
    doctor_name = (
        f"Dr. {slot['doctor_first_name']} {slot['doctor_last_name']}"
    )
    price = f"{slot['currency']} {slot['price']:.2f}"
    return (
        f"{start_at:%A, %d %B %Y at %H:%M} — {doctor_name} — "
        f"{slot['service_name']} ({slot['duration_minutes']} min, {price})"
    )


def _clear_booking_state():
    st.session_state.available_appointment_slots = []
    st.session_state.pending_appointment = None
    st.session_state.slot_notice = None
    st.session_state.slot_options_version += 1

# -------------------------
# PAGE CONFIGURATION
# -------------------------

st.set_page_config(
    page_title="Medical AI Call Center",
    page_icon="🏥",
    layout="centered"
)

st.title("🏥 Medical Assistant")
st.caption("Your virtual medical assistant")


# -------------------------
# SESSION STATE
# -------------------------

if "messages" not in st.session_state:
    st.session_state.messages = []

if "current_patient_id" not in st.session_state:
    st.session_state.current_patient_id = None

if "available_appointment_slots" not in st.session_state:
    st.session_state.available_appointment_slots = []

if "pending_appointment" not in st.session_state:
    st.session_state.pending_appointment = None

if "slot_notice" not in st.session_state:
    st.session_state.slot_notice = None

if "slot_options_version" not in st.session_state:
    st.session_state.slot_options_version = 0

# -------------------------
# PATIENT IDENTIFICATION
# -------------------------

st.header("Patient Information")

patient_search = st.text_input(
    "Enter patient name",
    placeholder="First name and last name..."
)

selected_patient = None

if patient_search.strip():

    patients = find_patient(patient_search.strip())

    if patients:

        patient_options = {
            f"{p[1]} {p[2]} | {p[0]}": p
            for p in patients
        }

        selected_label = st.selectbox(
            "Select patient",
            options=list(patient_options.keys())
        )

        selected_patient = patient_options[selected_label]

        patient_id = selected_patient[0]

        st.success(
            f"Patient recognized: {selected_patient[1]} {selected_patient[2]}"
        )

        # Reset the in-session chat when the selected patient changes.

        if st.session_state.current_patient_id != patient_id:

            st.session_state.current_patient_id = patient_id
            st.session_state.messages = []
            _clear_booking_state()

    else:

        st.warning("No patient found in the database.")

        # Hide any previously selected patient's conversation
        st.session_state.current_patient_id = None
        st.session_state.messages = []
        _clear_booking_state()

if selected_patient is None:
    _clear_booking_state()

# -------------------------
# CHAT INTERFACE
# -------------------------

if selected_patient is not None:

    st.divider()

    st.subheader("💬 Medical Assistant Chat")

    chat_container = st.container(
        height=500,
        border=True,
        autoscroll=True
    )

    with chat_container:
        for message in st.session_state.messages:
            with st.chat_message(message["role"]):
                st.markdown(message["content"])

    # Chat input at the bottom of the interface

    prompt = st.chat_input(
        "Write your message here..."
    )

    if prompt:

        _clear_booking_state()

        # Display patient's message

        st.session_state.messages.append({
            "role": "user",
            "content": prompt
        })

        with chat_container:
            with st.chat_message("user"):
                st.markdown(prompt)

        conversation_context = get_conversation_context(
            st.session_state.messages[:-1],
            max_messages=10
            )
        # -------------------------
        # TRIAGE AGENT
        # -------------------------

        with chat_container:
            with st.chat_message("assistant"):

                with st.spinner("Analyzing your request..."):
                    agent_result, attempted_agents = run_agent_workflow(
                        prompt,
                        conversation_context,
                    )
                    response = agent_result["answer"]
                    category = " -> ".join(attempted_agents) or "no_answer"
                    st.session_state.available_appointment_slots = (
                        agent_result.get("available_slots", [])
                    )

                st.markdown(response)

        # -------------------------
        # SAVE MESSAGE IN SESSION
        # -------------------------

        st.session_state.messages.append({
            "role": "assistant",
            "content": response
        })

        # Show detected category

        with st.expander("Request classification"):
            st.write(f"Category: {category}")

    if st.session_state.slot_notice:
        st.warning(st.session_state.slot_notice)
        st.session_state.slot_notice = None

    available_slots = st.session_state.available_appointment_slots
    if available_slots:
        st.divider()
        st.subheader("Available appointment slots")
        selected_slot_index = st.selectbox(
            "Choose a slot",
            options=range(len(available_slots)),
            index=None,
            format_func=lambda index: _format_appointment_slot(
                available_slots[index]
            ),
            key=f"appointment_slot_{st.session_state.slot_options_version}",
            placeholder="Select an available time",
        )

        if selected_slot_index is None:
            st.session_state.pending_appointment = None
        else:
            selected_slot = available_slots[selected_slot_index]
            st.session_state.pending_appointment = selected_slot
            st.markdown(
                f"**Selected:** {_format_appointment_slot(selected_slot)}"
            )
            with st.form(
                key=f"submit_appointment_{st.session_state.slot_options_version}"
            ):
                submitted = st.form_submit_button("Book appointment")

            if submitted:
                try:
                    appointment_id = book_appointment(
                        patient_id=st.session_state.current_patient_id,
                        doctor_id=selected_slot["doctor_id"],
                        service_id=selected_slot["service_id"],
                        start_at=selected_slot["start_at"],
                        end_at=selected_slot["end_at"],
                    )
                except ValueError as error:
                    st.session_state.slot_notice = str(error)
                    st.session_state.available_appointment_slots = (
                        get_available_appointment_slots(
                            service_id=selected_slot["service_id"],
                            appointment_date=selected_slot["start_at"].date(),
                            doctor_id=selected_slot["doctor_id"],
                        )
                    )
                    st.session_state.pending_appointment = None
                    st.session_state.slot_options_version += 1
                    st.rerun()

                if appointment_id is None:
                    st.session_state.slot_notice = (
                        "That slot was just taken. Please choose another "
                        "available time."
                    )
                    st.session_state.available_appointment_slots = (
                        get_available_appointment_slots(
                            service_id=selected_slot["service_id"],
                            appointment_date=selected_slot["start_at"].date(),
                            doctor_id=selected_slot["doctor_id"],
                        )
                    )
                    st.session_state.pending_appointment = None
                    st.session_state.slot_options_version += 1
                    st.rerun()

                confirmation = (
                    "Your appointment is booked. "
                    f"Confirmation number: {appointment_id}."
                )
                st.session_state.messages.append({
                    "role": "assistant",
                    "content": confirmation,
                })
                _clear_booking_state()
                st.rerun()
