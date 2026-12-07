"""STAND-INS for Person 1, 2 and 3's functions, so the app and the evaluation run before they exist.

Everything here is FAKE and says so ("[STUB]", "STUB-FACT-..."). No real policy facts, versions or dates.
Delete this file once USE_STUBS=0 works.
"""
import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

from policyqa import config
from policyqa.ingest import registry
from policyqa.permissions import can_approve, can_read, can_upload
from policyqa.schemas import (AnswerResult, Chunk, Citation, Claim, ComparisonResult, Difference,
                              DocumentRecord, Passage, User)

_SEED = [  # title, family_id, department, visibility, [(section, text)]
    ("[STUB] Expense Policy", "STUB-FIN-001", "Finance", "everyone",
     [("1. Receipts", "Receipts are required above a limit. STUB-FACT-RECEIPTS."),
      ("2. Approvals", "Expense approvals follow a chain of managers. STUB-FACT-APPROVALS.")]),
    ("[STUB] Leave Policy", "STUB-HR-001", "HR", "everyone",
     [("1. Annual Leave", "Annual leave days accrue every month. STUB-FACT-LEAVE.")]),
    ("[STUB] IT Incident Runbook", "STUB-IT-001", "IT", "department_only",
     [("1. Incidents", "Security incidents are escalated to the response team. STUB-FACT-INCIDENT.")]),
]
_STOPWORDS = {"the", "and", "for", "are", "what", "from", "how", "who", "when", "does", "can", "with",
              "this", "that", "any", "may", "about", "which", "there", "have", "many", "much"}

_docs: dict[str, DocumentRecord] = {}
_chunks: dict[str, list[Chunk]] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _add(record: DocumentRecord, sections: list[tuple[str, str]]) -> None:
    _docs[record.doc_id] = record
    _chunks[record.doc_id] = [Chunk(chunk_id=f"{record.doc_id}#{i:03d}", doc_id=record.doc_id,
                                    section=section, page=1, text=text)
                              for i, (section, text) in enumerate(sections)]


def reset() -> None:
    """Back to the three seed documents (used by tests)."""
    _docs.clear()
    _chunks.clear()
    for title, family, department, visibility, sections in _SEED:
        digest = hashlib.sha256(title.encode()).hexdigest()
        _add(DocumentRecord(doc_id=digest[:12], family_id=family, title=title, department=department,
                            visibility=visibility, status="current", source_file="stub", file_hash=digest,
                            uploaded_by="admin", uploaded_at=_now()), sections)


reset()


# ------------------------------------------------------------------ Person 1: intake and registry
def preview_metadata(path: str) -> dict:
    name = Path(path).stem
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return {"title": name, "family_id": slug, "version_label": "", "effective_date": "",
            "last_revised": "", "approved_by_in_doc": ""}


def ingest_file(path: str, department: str, visibility: str, uploader: User, overrides: dict | None = None,
                valid_from: str = "", valid_until: str = "") -> DocumentRecord:
    if not can_upload(uploader, department):
        raise PermissionError(f"{uploader.user_id} may not upload to {department}")
    registry.check_validity(valid_from, valid_until)
    meta = {**preview_metadata(path), **(overrides or {})}
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if digest[:12] in _docs:
        return get_document(digest[:12])
    version_id = max((d.version_id for d in _docs.values() if d.family_id == meta["family_id"]), default=0) + 1
    record = DocumentRecord(doc_id=digest[:12], department=department, visibility=visibility, status="current",
                            source_file=Path(path).name, file_hash=digest, uploaded_by=uploader.user_id,
                            uploaded_at=_now(), version_id=version_id, valid_from=valid_from,
                            valid_until=valid_until, **meta)
    _add(record, [("", f"[STUB] contents of {Path(path).name}")])
    return get_document(record.doc_id)


def set_validity(doc_id: str, valid_from: str, valid_until: str, user: User) -> DocumentRecord:
    if not can_upload(user, _docs[doc_id].department):
        raise PermissionError("Only the administrator can change document dates")
    registry.check_validity(valid_from, valid_until)
    _docs[doc_id] = _docs[doc_id].model_copy(update={"valid_from": valid_from, "valid_until": valid_until})
    return get_document(doc_id)


def approve_document(doc_id: str, approver: User) -> DocumentRecord:
    if not can_approve(approver, get_document(doc_id).department):
        raise PermissionError(f"{approver.user_id} may not approve documents")
    raise ValueError("only a pending document can be approved")


def _all() -> list[DocumentRecord]:
    return registry.with_live_status(list(_docs.values()), registry.today())


def get_document(doc_id: str) -> DocumentRecord:
    found = next((d for d in _all() if d.doc_id == doc_id), None)
    if found is None:
        raise KeyError(doc_id)
    return found


def get_chunks(doc_id: str) -> list[Chunk]:
    return list(_chunks.get(doc_id, []))


def list_documents(user: User) -> list[DocumentRecord]:
    return [d for d in _all() if can_read(user, d)]


def list_versions(family_id: str, user: User) -> list[DocumentRecord]:
    return [d for d in list_documents(user) if d.family_id == family_id]


def searchable_doc_ids(user: User, include_superseded: bool = False) -> list[str]:
    allowed = {"current", "unknown"} | ({"superseded"} if include_superseded else set())
    return [d.doc_id for d in list_documents(user) if d.status in allowed]


# ------------------------------------------------------------------ Person 2: search (very simple)
def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 2} - _STOPWORDS


def search(query: str, user: User, k: int = 6, include_superseded: bool = False,
           doc_ids: list[str] | None = None) -> list[Passage]:
    allowed = set(searchable_doc_ids(user, include_superseded))
    if doc_ids is not None:
        allowed &= set(doc_ids)
    q = _words(query)
    scored = []
    for doc_id in allowed:
        for chunk in _chunks[doc_id]:
            score = len(q & _words(chunk.section + " " + chunk.text)) / len(q) if q else 0.0
            if score > 0:
                scored.append((score, chunk))
    scored.sort(key=lambda s: (-s[0], s[1].chunk_id))
    return [Passage(chunk=c, doc=get_document(c.doc_id), score=s, rank=i) for i, (s, c) in enumerate(scored[:k], start=1)]


# ------------------------------------------------------------------ Person 3: answering and comparison
def _citation(chunk: Chunk) -> Citation:
    doc = get_document(chunk.doc_id)
    return Citation(chunk_id=chunk.chunk_id, doc_id=chunk.doc_id, title=doc.title, version_label=doc.version_label,
                    effective_date=doc.effective_date, section=chunk.section, page=chunk.page, quote=chunk.text)


def answer_question(question: str, user: User) -> AnswerResult:
    base = {"model": "stub", "prompt_version": "stub-0", "latency_ms": 1}
    if len(question.split()) < 3:
        return AnswerResult(decision="clarify", answer="I need a little more detail.",
                            clarifying_question="Which policy or topic do you mean?", **base)
    passages = search(question, user, config.TOP_K)
    if not passages or passages[0].score < config.ABSTAIN_SCORE:
        return AnswerResult(decision="abstain", passages=passages,
                            answer="Not found in the documents you can read. No passage supports an answer.", **base)
    top = passages[0]
    warnings = ["This document states no version or effective date."] if top.doc.status == "unknown" else []
    return AnswerResult(decision="answer_with_warning" if warnings else "answer", answer=top.chunk.text,
                        claims=[Claim(text=top.chunk.text, citations=[_citation(top.chunk)])],
                        warnings=warnings, passages=passages, **base)


def compare_documents(doc_id_a: str, doc_id_b: str, user: User, topic: str | None = None) -> ComparisonResult:
    a, b = get_document(doc_id_a), get_document(doc_id_b)
    if not (can_read(user, a) and can_read(user, b)):
        raise PermissionError("you may not read one of these documents")
    chunk_a, chunk_b = _chunks[a.doc_id][0], _chunks[b.doc_id][0]
    difference = Difference(section=chunk_a.section, change="changed", summary="[STUB] example difference",
                            citation_a=_citation(chunk_a), citation_b=_citation(chunk_b))
    return ComparisonResult(doc_a=a, doc_b=b, differences=[difference], warnings=["Stub comparison."])
