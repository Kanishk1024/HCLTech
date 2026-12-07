"""TEMPORARY stand-in for Person 1's registry (policyqa/ingest/api.py).

Delete this file once policyqa/ingest/api.py exists: search.py switches to the
real registry automatically. It implements only the three functions search
needs, with the same names and the same access rule as Person 1's brief.
"""
from policyqa.permissions import can_read
from policyqa.retrieval import index
from policyqa.schemas import Chunk, DocumentRecord, User

_documents: dict[str, DocumentRecord] = {}
_chunks: dict[str, list[Chunk]] = {}


def load(docs: list[DocumentRecord], chunks: list[Chunk]) -> None:
    """Replace the stub's contents and index the chunks."""
    _documents.clear()
    _chunks.clear()
    for doc in docs:
        _documents[doc.doc_id] = doc
        _chunks[doc.doc_id] = []
    for chunk in chunks:
        _chunks[chunk.doc_id].append(chunk)
    index.add_chunks(chunks, {d.doc_id: d.title for d in docs})


def searchable_doc_ids(user: User, include_superseded: bool = False) -> list[str]:
    statuses = {"current", "unknown"} | ({"superseded"} if include_superseded else set())
    return [d.doc_id for d in _documents.values() if d.status in statuses and can_read(user, d)]


def get_chunks(doc_id: str) -> list[Chunk]:
    return list(_chunks.get(doc_id, []))


def get_document(doc_id: str) -> DocumentRecord:
    return _documents[doc_id]
