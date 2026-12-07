import chromadb
from sentence_transformers import SentenceTransformer
import os

embedding_model = SentenceTransformer("all-MiniLM-L6-v2")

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


def retrieve_context(query):

    embedding = embedding_model.encode(query).tolist()

    results = collection.query(
        query_embeddings=[embedding],
        n_results=2
    )

    docs = results["documents"][0]

    return "\n".join(docs)