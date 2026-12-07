from agents.rag import load_documents

document_count = load_documents()

print(f"Loaded {document_count} medical documents.")