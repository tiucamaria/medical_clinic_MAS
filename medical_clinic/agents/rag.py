from pathlib import Path

import chromadb
from sentence_transformers import SentenceTransformer


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DOCUMENTS_PATH = PROJECT_ROOT / "medical_docs"
CHROMA_PATH = PROJECT_ROOT / "chroma_db"
SUPPORTED_EXTENSIONS = {".md", ".txt"}

embedding_model = SentenceTransformer("all-MiniLM-L6-v2")
client = chromadb.PersistentClient(path=str(CHROMA_PATH))
collection = client.get_or_create_collection(name="medical_knowledge")

_indexed_files = {}


def _document_paths():
    if not DOCUMENTS_PATH.is_dir():
        raise FileNotFoundError(
            f"Medical documents directory not found: {DOCUMENTS_PATH}"
        )

    return sorted(
        path
        for path in DOCUMENTS_PATH.iterdir()
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
    )


def load_documents():
    global _indexed_files

    paths = _document_paths()
    current_files = {
        path.name: (path.stat().st_mtime_ns, path.stat().st_size)
        for path in paths
    }

    documents = []
    embeddings = []
    metadatas = []
    identifiers = []

    for path in paths:
        text = path.read_text(encoding="utf-8")
        documents.append(text)
        embeddings.append(embedding_model.encode(text).tolist())
        metadatas.append({"source": path.name})
        identifiers.append(path.name)

    if identifiers:
        collection.upsert(
            documents=documents,
            embeddings=embeddings,
            metadatas=metadatas,
            ids=identifiers,
        )

    stored = collection.get(include=["metadatas"])
    stale_ids = [
        identifier
        for identifier, metadata in zip(
            stored["ids"],
            stored["metadatas"] or [],
        )
        if identifier not in current_files
        or metadata is None
        or metadata.get("source") not in current_files
    ]
    if stale_ids:
        collection.delete(ids=stale_ids)

    _indexed_files = current_files
    return len(identifiers)


def retrieve_context(query):
    paths = _document_paths()
    current_files = {
        path.name: (path.stat().st_mtime_ns, path.stat().st_size)
        for path in paths
    }
    if current_files != _indexed_files:
        load_documents()

    source_names = list(current_files)
    if not source_names:
        return {"documents": [], "sources": []}

    embedding = embedding_model.encode(query).tolist()
    results = collection.query(
        query_embeddings=[embedding],
        n_results=min(2, len(source_names)),
        where={"source": {"$in": source_names}},
    )

    documents = results["documents"][0] or []
    metadatas = results["metadatas"][0] or []
    retrieved = [
        (document, metadata["source"])
        for document, metadata in zip(documents, metadatas)
        if document and metadata and metadata.get("source") in current_files
    ]

    return {
        "documents": [document for document, _ in retrieved],
        "sources": list(dict.fromkeys(source for _, source in retrieved)),
    }
