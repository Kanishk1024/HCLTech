from typing import Literal, Optional
from pydantic import BaseModel

Department = Literal["HR", "Finance", "Legal", "IT", "Operations", "General"]
Role = Literal["employee", "head", "admin"]
Visibility = Literal["everyone", "department_only"]
# scheduled = not available yet, expired = past its "available until" date
DocStatus = Literal["current", "superseded", "pending", "unknown", "scheduled", "expired"]
Decision = Literal["answer", "answer_with_warning", "clarify", "abstain"]


class User(BaseModel):
    user_id: str
    name: str
    department: Department
    role: Role
    # Approved extension: explicit extra read grants; upload/approval use home department.
    readable_departments: list[Department] = []
    account_status: Literal["active", "flagged", "disabled"] = "active"


class DocumentRecord(BaseModel):
    doc_id: str                 # first 12 hex chars of the file's SHA-256
    family_id: str              # policy ID if stated, else a slug of the title; same for all versions
    title: str
    department: Department
    visibility: Visibility
    version_label: str = ""     # "" means not stated in the document
    effective_date: str = ""    # ISO date "2026-01-01", "" if not found
    last_revised: str = ""
    approved_by_in_doc: str = ""  # the "Approved By" line in the document, if any
    status: DocStatus
    source_file: str
    file_hash: str
    uploaded_by: str            # user_id
    uploaded_at: str            # ISO timestamp
    approved_by: str = ""       # user_id of the approver in our system
    approved_at: str = ""
    version_id: int = 1         # our own number: 1, 2, 3... for each upload of the same policy
    valid_from: str = ""        # ISO date set by the admin; "" = available immediately
    valid_until: str = ""       # ISO date set by the admin, inclusive; "" = no end date


class Chunk(BaseModel):
    chunk_id: str               # f"{doc_id}#{index:03d}"
    doc_id: str
    section: str                # "3. Approval Thresholds", "" if the file has no headings
    page: int                   # first page of the chunk, 1-based; 0 for files without pages
    text: str                   # raw text exactly as extracted; the citation check matches quotes against it


class Passage(BaseModel):
    chunk: Chunk
    doc: DocumentRecord         # read fresh from the registry at search time
    score: float                # reranker relevance, 0 to 1
    rank: int                   # 1 is best


class Citation(BaseModel):
    chunk_id: str
    doc_id: str
    title: str
    version_label: str
    effective_date: str
    section: str
    page: int
    quote: str                  # word-for-word text from the chunk


class Claim(BaseModel):
    text: str
    citations: list[Citation]


class AnswerResult(BaseModel):
    decision: Decision
    answer: str                 # shown to the user; for abstain, says what evidence is missing
    claims: list[Claim] = []
    warnings: list[str] = []    # version unknown, conflict found, a claim was dropped
    clarifying_question: Optional[str] = None
    passages: list[Passage] = []  # what search returned, for display and the audit log
    model: str = ""
    prompt_version: str = ""
    latency_ms: int = 0


class Difference(BaseModel):
    section: str
    change: Literal["added", "removed", "changed"]
    summary: str
    citation_a: Optional[Citation] = None
    citation_b: Optional[Citation] = None


class ComparisonResult(BaseModel):
    doc_a: DocumentRecord
    doc_b: DocumentRecord
    differences: list[Difference]
    warnings: list[str] = []
