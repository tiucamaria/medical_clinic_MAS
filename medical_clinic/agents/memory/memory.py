import chromadb
from sentence_transformers import SentenceTransformer

embedding_model = SentenceTransformer("all-MiniLM-L6-v2")

client = chromadb.PersistentClient(path="./chroma_db")

collection = client.get_or_create_collection(
    name="patient_memory"
)

class PatientMemory:

    def add_record(self, patient, query, response, category):

        embedding = embedding_model.encode(query).tolist()

        collection.add(
            documents=[query],
            embeddings=[embedding],
            metadatas=[{
                "patient": patient,
                "response": response,
                "category": category
            }],
            ids=[f"{patient}_{query[:30]}"]
        )

    def search(self, query, patient=None):

        embedding = embedding_model.encode(query).tolist()

        if patient:
            return collection.query(
                query_embeddings=[embedding],
                n_results=1,
                where={"patient": patient}
            )

        return collection.query(
            query_embeddings=[embedding],
            n_results=1
        )