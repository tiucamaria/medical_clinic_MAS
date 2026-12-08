# medical_clinic_MAS

## Medical clinic assistant

The assistant can:

- Answer medical-information questions using relevant material retrieved from
  the clinic's knowledge base. It does not diagnose or invent medical advice.
- Look up clinic procedures and prices from the database.
- Help book appointments by collecting patient and slot details, then checking
  availability in the database. It can also find and cancel an appointment
  after the patient explicitly confirms the cancellation.
- Recognize possible emergencies and advise contacting local emergency
  services.

The default app routes requests to specialized agents for appointments,
medical information, and billing. The Request trace tab shows how each request
was routed and which model and database services were called.

Run the assistant and its request-trace dashboard from the application
directory:

```powershell
cd medical_clinic
streamlit run app.py
```

Alternatively, from the repository root:

```powershell
streamlit run medical_clinic/app.py
```

Use the Conversation tab to chat and the Request trace tab to inspect routing
stages and calls to Ollama, ChromaDB, embeddings, and PostgreSQL. The app keeps
the last 20 request traces in the Streamlit session. Trace details may contain
patient data, so use it only in a trusted environment.

## Single-agent assistant

To run the alternate flow, open another terminal in `medical_clinic` and start:

```powershell
streamlit run single_agent_app.py --server.port 8502
```

The original `app.py` uses the multi-agent flow. `single_agent_app.py` uses one
general-purpose LLM for the conversation and reuses the same RAG and database
services. Both apps can run at the same time on ports 8501 and 8502.

## Agent benchmarks

Benchmark both architectures on shared golden questions, including full
response latency and per-response LLM-judge scores, using the instructions in
[benchmarks/README.md](./benchmarks/README.md).