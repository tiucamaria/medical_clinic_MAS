import streamlit as st
from psycopg import Error as PsycopgError

from agents import (
    billing_agent,
    medical_info_agent,
    scheduling_agent,
)
from agents.triage import triage_agent
from database.connection import check_database_connection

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

st.title("Medical Clinic Assistant")
st.caption(
    "Ask about appointments, medical information, or billing. "
    "If you may be experiencing a medical emergency, contact local emergency services."
)

if "messages" not in st.session_state:
    st.session_state.messages = [
        {
            "role": "assistant",
            "content": "Hello! How can I help you today?",
        }
    ]

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

prompt = st.chat_input("Ask a question or describe what you need")

if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})

    with st.chat_message("user"):
        st.markdown(prompt)

    agents_by_category = {
        "appointment": scheduling_agent,
        "medical_info": medical_info_agent,
        "billing": billing_agent,
    }

    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            category = triage_agent(prompt)
            if category == "emergency":
                response = (
                    "This may be a medical emergency. Contact local emergency "
                    "services immediately or go to the nearest emergency department."
                )
            else:
                agent = agents_by_category.get(category)
                if agent is None:
                    response = (
                        "I'm sorry, I couldn't understand your request. "
                        "Please try asking about appointments, medical information, or billing."
                    )
                else:
                    response = agent(prompt)

        st.markdown(response)

    st.session_state.messages.append(
        {"role": "assistant", "content": response}
    )
