"""The only supported entry points into retrieval, as agreed in
team/00_shared_contract.md. Other people's code imports from here, never from
embeddings.py, index.py or search.py directly.

    index_chunks(chunks) -> int          Person 1, after saving or approving a document
    delete_document(doc_id) -> None      removes a document from the index
    search(query, user, ...) -> passages Person 3, before generating an answer
    backfill_gemini() -> int             extra: add Gemini vectors missed while Gemini was down
"""
from policyqa.retrieval import index
from policyqa.retrieval.index import backfill_gemini
from policyqa.retrieval.search import _registry, search
from policyqa.schemas import Chunk

__all__ = ["index_chunks", "delete_document", "search", "backfill_gemini"]


def index_chunks(chunks: list[Chunk]) -> int:
    """Embed and store chunks. Returns how many were indexed.

    Every chunk always goes into the local index; the Gemini index gets them
    too unless Gemini is unavailable (a warning is printed in that case).
    """
    titles = {}
    for doc_id in {c.doc_id for c in chunks}:
        try:
            titles[doc_id] = _registry().get_document(doc_id).title
        except Exception:
            titles[doc_id] = ""  # never fail an upload over a missing title
    return index.add_chunks(chunks, titles)["local"]


def delete_document(doc_id: str) -> None:
    """Remove every chunk of one document from the index."""
    index.delete_document(doc_id)
