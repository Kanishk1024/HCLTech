"""Vector index of chunks, stored in Chroma.

There are two collections, because vectors from different models cannot be
compared: COLLECTIONS["gemini"] for Gemini vectors and COLLECTIONS["local"]
for the local backup model. Both use cosine distance.

Only doc_id, section, page and title are stored as metadata. Status,
department and visibility live in the registry (Person 1), because they change
when a version is approved. Access is enforced by passing the list of allowed
doc_ids into query(), which Chroma applies during the search itself.
"""
import chromadb

from policyqa import config
from policyqa.retrieval.embeddings import embed_documents
from policyqa.schemas import Chunk

COLLECTIONS = {"gemini": "policies_gemini", "local": "policies_local"}

_client = None
_client_path = None


def _collection(model: str):
    global _client, _client_path
    if model not in COLLECTIONS:
        raise ValueError(f"unknown model {model!r}, expected 'gemini' or 'local'")
    if _client is None or _client_path != config.CHROMA_DIR:
        config.CHROMA_DIR.mkdir(parents=True, exist_ok=True)
        _client = chromadb.PersistentClient(path=str(config.CHROMA_DIR))
        _client_path = config.CHROMA_DIR
    # No embedding function: we always pass our own vectors, so Chroma never
    # downloads or runs a model of its own.
    return _client.get_or_create_collection(
        COLLECTIONS[model],
        configuration={"hnsw": {"space": "cosine"}},
        embedding_function=None,
    )


def embed_text(title: str, section: str, text: str) -> str:
    """The text that gets embedded. Title and section help matching; the stored
    document is always the raw chunk text."""
    return f"{title} | {section}\n{text}"


def _upsert(model: str, ids, vectors, documents, metadatas) -> int:
    _collection(model).upsert(
        ids=ids, embeddings=vectors, documents=documents, metadatas=metadatas
    )
    return len(ids)


def add_chunks(chunks: list[Chunk], titles: dict[str, str]) -> dict[str, int]:
    """Embed chunks and store them in both collections.

    titles maps doc_id to the document title. Returns how many chunks went into
    each collection; "gemini" is 0 when Gemini was unavailable.
    """
    if not chunks:
        return {"gemini": 0, "local": 0}

    ids = [c.chunk_id for c in chunks]
    documents = [c.text for c in chunks]
    metadatas = [
        {
            "doc_id": c.doc_id,
            "section": c.section or "",
            "page": int(c.page or 0),
            "title": titles.get(c.doc_id, "") or "",
        }
        for c in chunks
    ]
    texts = [embed_text(m["title"], m["section"], c.text) for m, c in zip(metadatas, chunks)]

    vectors = embed_documents(texts)
    counts = {"gemini": 0, "local": 0}
    counts["local"] = _upsert("local", ids, vectors["local"], documents, metadatas)
    if vectors["gemini"] is not None:
        counts["gemini"] = _upsert("gemini", ids, vectors["gemini"], documents, metadatas)
    else:
        print(f"[index] Gemini unavailable: {len(ids)} chunks indexed locally only. "
              "Run backfill_gemini() later.")
    return counts


def delete_document(doc_id: str) -> None:
    """Remove every chunk of one document from both collections."""
    for model in COLLECTIONS:
        _collection(model).delete(where={"doc_id": doc_id})


def query(vector: list[float], model: str, allowed_doc_ids: list[str],
          n: int = 20) -> list[tuple[str, float]]:
    """Closest chunks to vector, searching only the allowed documents.

    model must be the label embed_query returned ("gemini" or "local").
    Returns (chunk_id, similarity) pairs, best first, where similarity is
    1 - cosine distance.
    """
    collection = _collection(model)
    if not allowed_doc_ids or collection.count() == 0:
        return []
    result = collection.query(
        query_embeddings=[vector],
        n_results=min(n, collection.count()),
        where={"doc_id": {"$in": list(allowed_doc_ids)}},
        include=["distances"],
    )
    return [(cid, 1.0 - dist) for cid, dist in zip(result["ids"][0], result["distances"][0])]


def backfill_gemini() -> int:
    """Add Gemini vectors for chunks that were indexed while Gemini was down.

    Returns how many chunks were added (0 if none were missing or Gemini is
    still unavailable).
    """
    local = _collection("local")
    gemini = _collection("gemini")
    have = set(gemini.get(include=[])["ids"])
    missing = [cid for cid in local.get(include=[])["ids"] if cid not in have]
    if not missing:
        return 0

    stored = local.get(ids=missing, include=["documents", "metadatas"])
    texts = [
        embed_text(m["title"], m["section"], doc)
        for doc, m in zip(stored["documents"], stored["metadatas"])
    ]
    vectors = embed_documents(texts)["gemini"]
    if vectors is None:
        return 0
    return _upsert("gemini", stored["ids"], vectors, stored["documents"], stored["metadatas"])


def count(model: str) -> int:
    return _collection(model).count()
