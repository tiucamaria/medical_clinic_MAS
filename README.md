# medical_clinic_MAS

## Medical clinic assistant

Run the assistant and its request-trace dashboard from the application
directory:

```powershell
cd medical_clinic
streamlit run app.py
```

Use the Conversation tab to chat and the Request trace tab to inspect routing
stages and calls to Ollama, ChromaDB, embeddings, and PostgreSQL. The app keeps
the last 20 request traces in the Streamlit session. Trace details may contain
patient data, so use it only in a trusted environment.