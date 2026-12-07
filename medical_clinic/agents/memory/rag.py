import chromadb
from sentence_transformers import SentenceTransformer
import os

from flow_trace import FlowTrace, traced_call

_EMBEDDING_MODEL = "all-MiniLM-L6-v2"
embedding_model = SentenceTransformer(_EMBEDDING_MODEL)

client = chromadb.PersistentClient(path="./chroma_db")

collection = client.get_or_create_collection(
    name="medical_knowledge"
)


def load_documents():

    docs_path = "./medical_docs"

    for filename in os.listdir(docs_path):

        path = os.path.join(docs_path, filename)

        with open(path, "r", encoding="utf-8") as f:
            text = f.read()

        embedding = embedding_model.encode(text).tolist()

        collection.add(
            documents=[text],
            embeddings=[embedding],
            metadatas=[{
                "source": filename
            }],
            ids=[filename]
        )


def retrieve_context(
    query: str,
    *,
    trace: FlowTrace | None = None,
) -> str:

    embedding = traced_call(
        trace,
        "SentenceTransformer.encode (RAG)",
        {"model": _EMBEDDING_MODEL, "query": query},
        lambda: embedding_model.encode(query).tolist(),
        summarize=lambda vector: {"dimensions": len(vector)},
    )

    results = traced_call(
        trace,
        "ChromaDB collection.query",
        {"collection": "medical_knowledge", "n_results": 2},
        lambda: collection.query(
            query_embeddings=[embedding],
            n_results=2,
        ),
    )

    docs = results["documents"][0]

    return "\n".join(docs)