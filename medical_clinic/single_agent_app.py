import streamlit as st
from psycopg import Error as PsycopgError

from agents.single_agent import handle_single_agent_request
from database.connection import check_database_connection

st.set_page_config(page_title="Medical Clinic Assistant - Single Agent")


@st.cache_data(ttl=60, show_spinner=False)
def verify_database_connection() -> bool:
    check_database_connection()
    return True


try:
    verify_database_connection()
except (RuntimeError, PsycopgError) as error:
    st.error(f"Unable to connect to the clinic database: {error}")
    st.stop()

st.title("Medical Clinic Assistant - Single Agent")
st.caption(
    "One general-purpose LLM handles appointments, medical information, and "
    "billing using the clinic's existing RAG and database services."
)

if "messages" not in st.session_state:
    st.session_state.messages = [
        {
            "role": "assistant",
            "content": "Hello! How can I help you today?",
        }
    ]

messages_box = st.container(height=500, border=True)
with messages_box:
    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

prompt = st.chat_input("Ask a question or describe what you need")

if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})

    with messages_box:
        with st.chat_message("user"):
            st.markdown(prompt)

        with st.chat_message("assistant"):
            with st.spinner("Thinking..."):
                try:
                    response = handle_single_agent_request(
                        prompt,
                        conversation_history=st.session_state.messages[-10:],
                    )
                except Exception as error:
                    st.error("The request failed.")
                    st.exception(error)
                else:
                    st.markdown(response)
                    st.session_state.messages.append(
                        {"role": "assistant", "content": response}
                    )
