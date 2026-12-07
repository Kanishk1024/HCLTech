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


# ---------- demo data, used by the tests and by compare.py when no real registry exists ----------

def _doc(doc_id, title, department, status="current", visibility="everyone", family=None):
    return DocumentRecord(
        doc_id=doc_id, family_id=family or doc_id, title=title, department=department,
        visibility=visibility, status=status, source_file=f"{doc_id}.pdf", file_hash=doc_id,
        uploaded_by="admin", uploaded_at="2026-12-07T00:00:00",
    )


DEMO_DOCS = [
    _doc("exp_v1", "Expense Reimbursement Policy", "Finance", status="superseded", family="ACME-FIN-001"),
    _doc("exp_v2", "Expense Reimbursement Policy", "Finance", family="ACME-FIN-001"),
    _doc("leave", "PTO and Leave Policy", "HR"),
    _doc("security", "Information Security Policy", "IT"),
    _doc("budget", "Finance Budget Approval SOP", "Finance", visibility="department_only"),
]

DEMO_CHUNKS = [
    Chunk(chunk_id="exp_v1#000", doc_id="exp_v1", section="2. General Principles", page=1,
          text="Policy ID: ACME-FIN-001. Reimbursement requests must be submitted within 30 calendar days of incurring the expense."),
    Chunk(chunk_id="exp_v1#001", doc_id="exp_v1", section="3. Approval Thresholds", page=1,
          text="Up to $100 | Direct manager\nOver $2,500 | VP of Finance + CFO"),
    Chunk(chunk_id="exp_v2#000", doc_id="exp_v2", section="2. General Principles", page=1,
          text="Policy ID: ACME-FIN-001. Reimbursement requests must be submitted within 45 calendar days of incurring the expense."),
    Chunk(chunk_id="exp_v2#001", doc_id="exp_v2", section="3. Approval Thresholds", page=1,
          text="Up to $100 | Direct manager\nOver $2,500 | VP of Finance + CFO"),
    Chunk(chunk_id="leave#000", doc_id="leave", section="2. Annual Leave", page=1,
          text="Full-time employees accrue 20 days of paid time off per calendar year."),
    Chunk(chunk_id="leave#001", doc_id="leave", section="3. Sick Leave", page=2,
          text="Employees receive 10 days of paid sick leave each year."),
    Chunk(chunk_id="security#000", doc_id="security", section="4. Passwords", page=2,
          text="Passwords must be at least 14 characters and changed every 90 days."),
    Chunk(chunk_id="security#001", doc_id="security", section="5. Incident Reporting", page=3,
          text="Report suspected security incidents to the IT service desk within 1 hour."),
    Chunk(chunk_id="budget#000", doc_id="budget", section="1. Annual Budget", page=1,
          text="The confidential annual operating budget for 2026 is 48 million dollars."),
    Chunk(chunk_id="budget#001", doc_id="budget", section="2. Budget Changes", page=1,
          text="Budget changes above 5 percent require CFO sign-off."),
]
