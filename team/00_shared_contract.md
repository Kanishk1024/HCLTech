# Shared contract: read this before your own document

Everyone on the team builds against this file. If you need to change anything here, tell the other three first, because their code depends on it.

## What we are building

Use Case 2 of the HCLTech hackathon: a policy question-answering assistant. Employees upload policy documents and ask questions. Every answer cites the document, section and page it came from, and the assistant declines when the documents do not support an answer. The architecture diagram is in `system-design.html` in the repo root.

## Who does what

| Person | Title | Owns | Document |
|---|---|---|---|
| 1 | Document Intake and Registry | `policyqa/ingest/`, `data/`, `scripts/seed.py` | `team/1_document_intake_and_registry.md` |
| 2 | Search and Retrieval | `policyqa/retrieval/` | `team/2_search_and_retrieval.md` |
| 3 | Grounded Answers and Trust Checks | `policyqa/answer/` | `team/3_grounded_answers_and_trust_checks.md` |
| 4 | App, Audit Log and Evaluation | `app.py`, `policyqa/audit.py`, `policyqa/users.py`, `eval/`, `README.md`, and the shared files below | `team/4_app_audit_and_evaluation.md` |

Only edit files you own. That keeps merges free of conflicts. Work on your own git branch (`p1-ingest`, `p2-retrieval`, `p3-answer`, `p4-app`) and merge to `main` at each stage below.

## Stages

1. **Stage 1, works alone.** Person 4 commits the shared files (`schemas.py`, `config.py`, `permissions.py`, `users.py`) first, copied from this document. Everyone then builds their module against stubs (fake data shaped like the schemas), so nobody waits for anybody.
2. **Stage 2, wired together.** Replace stubs with real calls in this order: intake, then retrieval, then answering, then the app.
3. **Stage 3, measured.** Run the evaluation, fix the worst failures, write the report and README.

## Data

We use the Policy RAG corpus: 10 synthetic "Acme Corp" policy PDFs and 1 real public employee handbook.

- Metadata: https://huggingface.co/datasets/mihai-chindris/policy-rag-corpus-metadata (metadata only, no PDFs)
- PDFs: the `docs/` folder of https://github.com/chindris-mihai-alexandru/policy-rag-app

Each Acme PDF starts with a header like this, followed by numbered sections ("1. Purpose", "2. General Principles"):

```
Acme Corp - Expense Reimbursement Policy
Policy ID: ACME-FIN-001
Effective Date: January 1, 2026
Last Revised: January 1, 2026
Approved By: Michael Torres, VP of Finance
```

The documents have a policy ID and dates but no version number. We never invent one. If a document states no version, we show "version not stated" with its effective date.

The corpus has no second versions, no contradictions and no restricted documents, so Person 1 writes five small extra documents to cover those cases (listed in Person 1's document).

## Departments, roles and access

Departments: `HR`, `Finance`, `Legal`, `IT`, `Operations` (the five categories in the dataset) and `General`.

Each document has an owner department and a visibility:

- `everyone`: any employee can read it. All 11 corpus documents are `everyone`, because policies such as leave or expenses apply to all staff. Everything in `General` is `everyone`.
- `department_only`: only that department and the administrator can read it.

| Role | Can read | Can upload to | Can approve a new version in |
|---|---|---|---|
| Employee of a department | Own department, General, and any `everyone` document | None | None |
| Department head | Same as employee | None | Own department (unused while only the administrator uploads) |
| Administrator | All | All | All, including General |

Changed after integration: only the administrator uploads, every user logs in with a password
(`data/app_users.csv`, `policyqa/auth.py`), and only the administrator can read the audit log.

A user's department and role come from the login, never from the chat text or the file.

Document status:

- `current`: in use.
- `superseded`: replaced by a newer approved version.
- `pending`: claims to be a new version of an existing policy and is waiting for approval. Not searchable.
- `unknown`: no effective date or version could be found. Searchable, but answers carry a warning.

A brand-new document becomes `current` (or `unknown`) on upload. A document whose policy ID or title matches an existing one becomes `pending` unless the uploader may approve in that department. Approving it marks the older version `superseded`.

## Repo layout

```
policyqa/
  schemas.py        shared data shapes (below)
  config.py         paths, model names, thresholds, reads .env
  permissions.py    access rules (below)
  users.py          demo users
  audit.py          audit log and feedback
  ingest/           Person 1
  retrieval/        Person 2
  answer/           Person 3
app.py              Streamlit app, Person 4
eval/               test questions, metrics script, report
data/policies/      the 11 corpus PDFs
data/extra/         Person 1's five extra documents
data/manifest.csv   filename, department, visibility for seeding
scripts/seed.py     loads everything in data/ as the administrator
storage/            registry.db, audit.db, chroma/ (in .gitignore)
tests/              test_ingest.py, test_retrieval.py, test_answer.py, test_app.py
team/               these documents
```

## Setup

The project venv currently has only `google-genai` and `sentence-transformers` installed. Everyone runs:

```
pip install pymupdf python-docx chromadb rank_bm25 sentence-transformers pydantic \
  streamlit python-dotenv python-dateutil google-genai ollama pandas pytest \
  langchain-core langchain-community langchain-text-splitters \
  langchain-google-genai langchain-chroma langchain-ollama
```

`.env` (never commit it):

```
GEMINI_API_KEY=...
GEMINI_MODEL=<the Gemini Flash model your key supports>
EMBED_MODEL=gemini-embedding-001
USE_LOCAL_MODELS=0
```

Gemini is the default for both the LLM and embeddings. The local models (Ollama `qwen2.5:3b`, `BAAI/bge-small-en-v1.5`) are backups for when Gemini is unreachable or rate-limited. Setting `USE_LOCAL_MODELS=1` forces them.

Where LangChain is used: document loaders and text splitters (Person 1), the Gemini embedding and Chroma wrappers (Person 2), the chat model with structured output (Person 3). The access filter, keyword search merge, evidence check and citation check are our own plain Python, because they are the security and trust logic and we must be able to explain every line.

## `policyqa/schemas.py`

```python
from typing import Literal, Optional
from pydantic import BaseModel

Department = Literal["HR", "Finance", "Legal", "IT", "Operations", "General"]
Role = Literal["employee", "head", "admin"]
Visibility = Literal["everyone", "department_only"]
DocStatus = Literal["current", "superseded", "pending", "unknown"]
Decision = Literal["answer", "answer_with_warning", "clarify", "abstain"]


class User(BaseModel):
    user_id: str
    name: str
    department: Department
    role: Role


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
```

## `policyqa/permissions.py`

```python
from policyqa.schemas import DocumentRecord, User


def can_read(user: User, doc: DocumentRecord) -> bool:
    if user.role == "admin":
        return True
    if doc.department == "General" or doc.visibility == "everyone":
        return True
    return doc.department == user.department


def can_upload(user: User, department: str) -> bool:
    return user.role == "admin" or department in (user.department, "General")


def can_approve(user: User, department: str) -> bool:
    if user.role == "admin":
        return True
    return user.role == "head" and department == user.department and department != "General"
```

## Function contract

These are the only functions other people call. Keep the names and signatures exact.

**Person 1, `policyqa/ingest/api.py`**

```python
def preview_metadata(path: str) -> dict                      # what was read from the file, for the uploader to confirm
def ingest_file(path: str, department: str, visibility: str,
                uploader: User, overrides: dict | None = None) -> DocumentRecord   # raises PermissionError
def approve_document(doc_id: str, approver: User) -> DocumentRecord               # raises PermissionError
def get_document(doc_id: str) -> DocumentRecord
def get_chunks(doc_id: str) -> list[Chunk]
def list_documents(user: User) -> list[DocumentRecord]       # only what this user may see
def list_versions(family_id: str, user: User) -> list[DocumentRecord]
def searchable_doc_ids(user: User, include_superseded: bool = False) -> list[str]
```

`searchable_doc_ids` is the single place that decides what a user may search: documents that pass `can_read` and are `current` or `unknown` (plus `superseded` when asked). `ingest_file` finishes by calling Person 2's `index_chunks`.

**Person 2, `policyqa/retrieval/api.py`**

```python
def index_chunks(chunks: list[Chunk]) -> int                 # returns how many were indexed
def delete_document(doc_id: str) -> None
def search(query: str, user: User, k: int = 6, include_superseded: bool = False,
           doc_ids: list[str] | None = None) -> list[Passage]
```

**Person 3, `policyqa/answer/api.py`**

```python
def answer_question(question: str, user: User) -> AnswerResult
def compare_documents(doc_id_a: str, doc_id_b: str, user: User,
                      topic: str | None = None) -> ComparisonResult   # raises PermissionError
```

**Person 4, `policyqa/audit.py` and `policyqa/users.py`**

```python
def log_answer(user: User, question: str, result: AnswerResult) -> int   # returns log_id
def log_event(user: User, event: str, detail: dict) -> None  # upload, approve, refused upload, comparison
def save_feedback(log_id: int, rating: str, comment: str, reviewer: User) -> None
def list_users() -> list[User]
def get_user(user_id: str) -> User
```

## Rules everyone follows

- The model never decides access. Access is decided by `permissions.py` and `searchable_doc_ids`, in code, before any text reaches the model.
- Never invent a version, date, clause or citation. Unknown values stay empty and are shown as unknown.
- The audit log stores chunk IDs, not passage text, so restricted text cannot leak through logs.
- `Chunk.text` is the raw extracted text. Do not clean, reword or prefix it, because quotes are checked against it.
- Temperature 0 for every model call, so reviewers can reproduce answers.
- Each person writes pytest tests for their own module in `tests/`.
