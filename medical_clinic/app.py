
from datetime import date, timedelta

import streamlit as st

from agents.orchestrator import run_agent_workflow
from database.appointments import (
    book_appointment,
    cancel_appointment,
    get_available_appointment_slots,
    get_patient_appointments,
    reschedule_appointment,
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


def _format_patient_appointment(appointment):
    return (
        f"{appointment[5]:%A, %d %B %Y at %H:%M} — "
        f"Dr. {appointment[1]} {appointment[2]} — {appointment[4]}"
    )


def _clear_booking_state():
    st.session_state.available_appointment_slots = []
    st.session_state.pending_appointment = None
    st.session_state.requested_appointment_time = None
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

if "requested_appointment_time" not in st.session_state:
    st.session_state.requested_appointment_time = None

if "slot_notice" not in st.session_state:
    st.session_state.slot_notice = None

if "slot_options_version" not in st.session_state:
    st.session_state.slot_options_version = 0

if "appointment_notice" not in st.session_state:
    st.session_state.appointment_notice = None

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
            st.session_state.appointment_notice = None
            _clear_booking_state()

    else:

        st.warning("No patient found in the database.")

        # Hide any previously selected patient's conversation
        st.session_state.current_patient_id = None
        st.session_state.messages = []
        st.session_state.appointment_notice = None
        _clear_booking_state()

if selected_patient is None:
    st.session_state.appointment_notice = None
    _clear_booking_state()

# -------------------------
# APPOINTMENT MANAGEMENT
# -------------------------

if selected_patient is not None:
    st.divider()
    if st.session_state.appointment_notice:
        notice_type, notice_text = st.session_state.appointment_notice
        if notice_type == "success":
            st.success(notice_text)
        else:
            st.warning(notice_text)
        st.session_state.appointment_notice = None

    with st.expander("Manage appointments", expanded=False):
        appointments = get_patient_appointments(
            st.session_state.current_patient_id,
            upcoming_only=True,
        )

        if not appointments:
            st.info("You have no upcoming appointments to manage.")
        else:
            appointment_options = {
                (
                    f"{_format_patient_appointment(appointment)} "
                    f"(#{str(appointment[0])[-8:]})"
                ): appointment
                for appointment in appointments
            }
            selected_appointment_label = st.selectbox(
                "Choose an upcoming appointment",
                options=list(appointment_options),
                key=f"manage_appointment_{st.session_state.current_patient_id}",
            )
            selected_appointment = appointment_options[
                selected_appointment_label
            ]
            appointment_id = selected_appointment[0]

            with st.form(key=f"cancel_appointment_{appointment_id}"):
                confirm_cancellation = st.checkbox(
                    "I confirm that I want to cancel this appointment."
                )
                cancel_submitted = st.form_submit_button("Cancel appointment")

            if cancel_submitted:
                if not confirm_cancellation:
                    st.warning("Please confirm before cancelling.")
                elif cancel_appointment(
                    appointment_id,
                    st.session_state.current_patient_id,
                ):
                    st.session_state.appointment_notice = (
                        "success",
                        "Your appointment has been cancelled.",
                    )
                    st.rerun()
                else:
                    st.session_state.appointment_notice = (
                        "warning",
                        "This appointment can no longer be cancelled.",
                    )
                    st.rerun()

            st.markdown("#### Reschedule")
            reschedule_date = st.date_input(
                "Choose a new date",
                value=date.today() + timedelta(days=1),
                min_value=date.today(),
                key=f"reschedule_date_{appointment_id}",
            )
            available_reschedule_slots = get_available_appointment_slots(
                service_id=selected_appointment[11],
                appointment_date=reschedule_date,
                doctor_id=selected_appointment[10],
                exclude_appointment_id=appointment_id,
            )
            available_reschedule_slots = [
                slot
                for slot in available_reschedule_slots
                if slot["start_at"] != selected_appointment[5]
            ]

            if available_reschedule_slots:
                with st.form(
                    key=(
                        f"reschedule_appointment_{appointment_id}_"
                        f"{reschedule_date.isoformat()}"
                    )
                ):
                    selected_reschedule_slot = st.selectbox(
                        "Choose a new appointment time",
                        options=range(len(available_reschedule_slots)),
                        index=None,
                        format_func=lambda index: _format_appointment_slot(
                            available_reschedule_slots[index]
                        ),
                        placeholder="Select an available time",
                    )
                    reschedule_submitted = st.form_submit_button(
                        "Confirm new time"
                    )

                if reschedule_submitted:
                    if selected_reschedule_slot is None:
                        st.warning("Please choose an available time.")
                    else:
                        new_slot = available_reschedule_slots[
                            selected_reschedule_slot
                        ]
                        try:
                            rescheduled = reschedule_appointment(
                                appointment_id,
                                st.session_state.current_patient_id,
                                new_slot["start_at"],
                                new_slot["end_at"],
                            )
                        except ValueError as error:
                            st.session_state.appointment_notice = (
                                "warning",
                                str(error),
                            )
                        else:
                            if rescheduled:
                                st.session_state.appointment_notice = (
                                    "success",
                                    "Your appointment has been rescheduled.",
                                )
                            else:
                                st.session_state.appointment_notice = (
                                    "warning",
                                    "That appointment or time is no longer "
                                    "available. Please choose another time.",
                                )
                        st.rerun()
            else:
                st.info(
                    "No available times for this doctor and service on "
                    f"{reschedule_date:%A, %d %B %Y}. Choose another date."
                )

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
                        st.session_state.current_patient_id,
                    )
                    response = agent_result["answer"]
                    category = " -> ".join(attempted_agents) or "no_answer"
                    st.session_state.available_appointment_slots = (
                        agent_result.get("available_slots", [])
                    )
                    st.session_state.requested_appointment_time = (
                        agent_result.get("requested_time")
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
        requested_time = st.session_state.requested_appointment_time
        matching_requested_slots = [
            slot
            for slot in available_slots
            if requested_time is not None
            and slot["start_at"].strftime("%H:%M") == requested_time
        ]
        requested_time_available = bool(matching_requested_slots)

        if requested_time_available:
            st.subheader("Confirm requested appointment")
            booking_options = matching_requested_slots
            if len(booking_options) == 1:
                selected_slot_index = 0
            else:
                selected_slot_index = st.selectbox(
                    "Choose a doctor for this time",
                    options=range(len(booking_options)),
                    index=None,
                    format_func=lambda index: _format_appointment_slot(
                        booking_options[index]
                    ),
                    key=f"appointment_slot_{st.session_state.slot_options_version}",
                    placeholder="Select a doctor",
                )
        else:
            booking_options = available_slots
            if requested_time is not None:
                st.warning(
                    f"No appointment is available at {requested_time}. "
                    "Choose one of these other available times."
                )
                st.subheader("Other available appointment slots")
            else:
                st.subheader("Available appointment slots")

            selected_slot_index = st.selectbox(
                "Choose a slot",
                options=range(len(booking_options)),
                index=None,
                format_func=lambda index: _format_appointment_slot(
                    booking_options[index]
                ),
                key=f"appointment_slot_{st.session_state.slot_options_version}",
                placeholder="Select an available time",
            )

        selected_slot = (
            booking_options[selected_slot_index]
            if selected_slot_index is not None
            else None
        )
        if selected_slot is None:
            st.session_state.pending_appointment = None
        else:
            st.session_state.pending_appointment = selected_slot
            st.markdown(
                f"**Selected:** {_format_appointment_slot(selected_slot)}"
            )

        with st.form(
            key=f"submit_appointment_{st.session_state.slot_options_version}"
        ):
            button_label = (
                "Confirm requested appointment"
                if requested_time_available
                else (
                    "Book selected alternative"
                    if requested_time is not None
                    else "Book appointment"
                )
            )
            submitted = st.form_submit_button(button_label)

        if submitted:
            if selected_slot is None:
                st.warning("Please select an available appointment time.")
            else:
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
