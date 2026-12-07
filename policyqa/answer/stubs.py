"""STUBS: stand-ins for Person 1's and Person 2's functions until their code is merged.

deps.py uses these only when policyqa.retrieval.api or policyqa.ingest.api does not exist.
When both are merged, delete this file and the fallback branches in deps.py.

Titles start with [STUB] so nobody mistakes this data for the real corpus. Values the
shared contract does not give (versions, most dates) are left empty, never invented.
"""
from policyqa.permissions import can_read
from policyqa.schemas import Chunk, DocumentRecord, Passage, User


def _doc(doc_id: str, family_id: str, title: str, department: str, effective_date: str = "") -> DocumentRecord:
    return DocumentRecord(
        doc_id=doc_id, family_id=family_id, title=title, department=department,
        visibility="everyone", effective_date=effective_date, status="current",
        source_file="stub", file_hash="stub", uploaded_by="stub", uploaded_at="",
    )


def _passage(doc: DocumentRecord, index: int, section: str, text: str, score: float, rank: int) -> Passage:
    chunk = Chunk(chunk_id=f"{doc.doc_id}#{index:03d}", doc_id=doc.doc_id, section=section, page=1, text=text)
    return Passage(chunk=chunk, doc=doc, score=score, rank=rank)


# Header values below are the example header in the shared contract.
EXPENSE = _doc("stub00000001", "ACME-FIN-001", "[STUB] Acme Corp - Expense Reimbursement Policy",
               "Finance", effective_date="2026-01-01")
QUICK_GUIDE = _doc("stub00000002", "stub-general-quick-guide", "[STUB] General Quick Guide", "General")
OTHER = _doc("stub00000003", "stub-unrelated", "[STUB] Unrelated Policy", "Operations")

# Set 1: a clear match.
CLEAR_MATCH = [
    _passage(EXPENSE, 1, "2. General Principles",
             "2. General Principles\nOriginal receipts are required for all expenses of $25.00 or more.", 0.92, 1),
]
# Set 2: two documents that disagree on a number (the planted 45 vs 60 days conflict).
DISAGREEMENT = [
    _passage(EXPENSE, 2, "4. Submission Deadlines",
             "4. Submission Deadlines\nExpense reimbursement requests must be submitted within 45 calendar days "
             "of the expense date.", 0.88, 1),
    _passage(QUICK_GUIDE, 1, "Expenses",
             "Expenses\nSubmit expense reimbursement requests within 60 days of the expense.", 0.81, 2),
]
# Set 3: irrelevant results with low scores.
IRRELEVANT = [
    _passage(OTHER, 1, "1. Purpose", "1. Purpose\nThis policy describes how meeting rooms are booked.", 0.06, 1),
    _passage(OTHER, 2, "2. Scope", "2. Scope\nThis policy applies to all office locations.", 0.04, 2),
]

ALL_PASSAGES = CLEAR_MATCH + DISAGREEMENT + IRRELEVANT
ALL_DOCS = {doc.doc_id: doc for doc in (EXPENSE, QUICK_GUIDE, OTHER)}


def search(query: str, user: User, k: int = 6, include_superseded: bool = False,
           doc_ids: list[str] | None = None) -> list[Passage]:
    q = query.lower()
    if "receipt" in q:
        results = CLEAR_MATCH
    elif "submit" in q or "deadline" in q:
        results = DISAGREEMENT
    else:
        results = IRRELEVANT
    if doc_ids is not None:
        results = [p for p in results if p.doc.doc_id in doc_ids]
    return [p for p in results if can_read(user, p.doc)][:k]


def get_document(doc_id: str) -> DocumentRecord:
    return ALL_DOCS[doc_id]


def get_chunks(doc_id: str) -> list[Chunk]:
    return [p.chunk for p in ALL_PASSAGES if p.doc.doc_id == doc_id]


def list_documents(user: User) -> list[DocumentRecord]:
    return [doc for doc in ALL_DOCS.values() if can_read(user, doc)]


def list_versions(family_id: str, user: User) -> list[DocumentRecord]:
    return [doc for doc in list_documents(user) if doc.family_id == family_id]
