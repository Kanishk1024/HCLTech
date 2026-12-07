"""Contracted intake API. Userless getters are trusted internal functions only."""
from datetime import datetime, timezone
import hashlib
from importlib import import_module
from pathlib import Path
import warnings

from policyqa import config
from policyqa.ingest import registry
from policyqa.ingest.chunker import chunk_pages
from policyqa.ingest.loaders import load_file
from policyqa.ingest.metadata import apply_overrides, extract_metadata, title_family
from policyqa.permissions import can_approve, can_read, can_upload
from policyqa.schemas import Chunk, DocumentRecord, User


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _optional_module(name: str):
    try:
        return import_module(name)
    except ModuleNotFoundError as exc:
        # A missing dependency INSIDE an existing teammate module is a real failure.
        if exc.name == name or name.startswith(exc.name + "."):
            warnings.warn(f"Standalone intake: {name} is absent", RuntimeWarning, stacklevel=3)
            return None
        raise


def _log_event(user: User, event: str, detail: dict) -> None:
    module = _optional_module("policyqa.audit")
    if module is not None:
        module.log_event(user, event, detail)


def _index_chunks(chunks: list[Chunk]) -> None:
    module = _optional_module("policyqa.retrieval.api")
    if module is not None:
        count = module.index_chunks(chunks)
        if count != len(chunks):
            raise RuntimeError("Retrieval did not confirm indexing every chunk; document remains pending")


def preview_metadata(path: str) -> dict:
    pages = load_file(path)
    return extract_metadata(pages[0].text, path)


def set_validity(doc_id: str, valid_from: str, valid_until: str, user: User) -> DocumentRecord:
    """Change when a stored version may be used. Administrator only."""
    record = get_document(doc_id)
    if not can_upload(user, record.department):
        raise PermissionError("Only the administrator can change document dates")
    registry.check_validity(valid_from, valid_until)
    with registry.connection() as db:
        db.execute("UPDATE documents SET valid_from = ?, valid_until = ? WHERE doc_id = ?",
                   (valid_from, valid_until, doc_id))
    _log_event(user, "validity_changed", {"doc_id": doc_id, "valid_from": valid_from, "valid_until": valid_until})
    return get_document(doc_id)


def ingest_file(path: str, department: str, visibility: str,
                uploader: User, overrides: dict | None = None,
                valid_from: str = "", valid_until: str = "") -> DocumentRecord:
    if not can_upload(uploader, department):
        # Account and permission refusal must still raise PermissionError if audit fails.
        try:
            _log_event(uploader, "upload_refused", {"department": department})
        finally:
            raise PermissionError("This account cannot upload to the selected department")
    registry.check_validity(valid_from, valid_until)
    if visibility not in ("everyone", "department_only"):
        raise ValueError("visibility must be everyone or department_only")
    if department == "General":
        visibility = "everyone"
    source = Path(path)
    if source.suffix.lower() not in (".pdf", ".docx", ".txt"):
        raise ValueError("Unsupported file type; use PDF, DOCX or TXT")
    if source.stat().st_size > config.MAX_UPLOAD_BYTES:
        raise ValueError("Upload exceeds the configured file-size limit")
    content = source.read_bytes()
    if len(content) > config.MAX_UPLOAD_BYTES:
        raise ValueError("Upload exceeds the configured file-size limit")
    file_hash = hashlib.sha256(content).hexdigest()
    doc_id = file_hash[:12]
    with registry.connection() as db:
        existing = db.execute("SELECT doc_id FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
        if existing:
            record = registry.document(db, doc_id)
            if record.file_hash != file_hash:
                raise ValueError("Document hash-prefix collision; nothing was overwritten")
            if not _visible_record(uploader, record):
                raise PermissionError("This document is not available to this account")
            return record
    originals = config.REGISTRY_DB.parent / "sources"
    originals.mkdir(parents=True, exist_ok=True)
    snapshot = originals / (doc_id + source.suffix.lower())
    if snapshot.exists() and hashlib.sha256(snapshot.read_bytes()).hexdigest() != file_hash:
        raise ValueError("Stored source hash does not match; refusing to overwrite it")
    if not snapshot.exists():
        try:
            with snapshot.open("xb") as stream:
                stream.write(content)
        except FileExistsError:
            if hashlib.sha256(snapshot.read_bytes()).hexdigest() != file_hash:
                raise ValueError("Concurrent source snapshot has a different hash")
    pages = load_file(str(snapshot))
    metadata = apply_overrides(extract_metadata(pages[0].text, str(source)), overrides)
    items = chunk_pages(pages, doc_id)
    if not items:
        raise ValueError("The document contains no indexable text")
    timestamp = _now()
    with registry.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        # Another upload may have finished parsing these same bytes concurrently.
        if db.execute("SELECT 1 FROM documents WHERE doc_id = ?", (doc_id,)).fetchone():
            record = registry.document(db, doc_id)
            if record.file_hash != file_hash:
                raise ValueError("Document hash-prefix collision")
            if not _visible_record(uploader, record):
                raise PermissionError("This document is not available to this account")
            return record
        all_docs = registry.documents(db)
        family = [d for d in all_docs if d.family_id == metadata["family_id"]]
        # Same title with a newly supplied ID is also a replacement, not a new policy.
        same_title = [d for d in all_docs if title_family(d.title) == title_family(metadata["title"])]
        if not family and same_title:
            if len({d.family_id for d in same_title}) != 1:
                raise ValueError("Title matches multiple policy families; correct the policy ID before upload")
            family = same_title
            metadata["family_id"] = same_title[0].family_id
        if family:
            if any(d.department != department for d in family):
                raise ValueError("Policy families cannot change owner department during upload")
            if any(d.visibility == "department_only" for d in family) and visibility == "everyone":
                raise ValueError("A replacement cannot widen a restricted policy's visibility")
        final_status = "current" if metadata["effective_date"] or metadata["version_label"] else "unknown"
        record = DocumentRecord(
            doc_id=doc_id, family_id=metadata["family_id"], title=metadata["title"],
            department=department, visibility=visibility,
            version_label=metadata["version_label"], effective_date=metadata["effective_date"],
            last_revised=metadata["last_revised"], approved_by_in_doc=metadata["approved_by_in_doc"],
            status="pending", source_file=str(snapshot.resolve()), file_hash=file_hash,
            uploaded_by=uploader.user_id, uploaded_at=timestamp,
            version_id=max((d.version_id for d in family), default=0) + 1,
            valid_from=valid_from, valid_until=valid_until,
        )
        registry.save(db, record, items)
    # Publication follows indexing. A real indexing failure leaves the old version active.
    _index_chunks(items)
    with registry.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if family:
            registry.activate(db, doc_id, uploader.user_id, timestamp)
        else:
            db.execute("UPDATE documents SET status = ? WHERE doc_id = ?", (final_status, doc_id))
        record = registry.document(db, doc_id)
    _log_event(uploader, "upload", {"doc_id": doc_id, "status": record.status,
                                  "chunk_ids": [c.chunk_id for c in items]})
    return record


def approve_document(doc_id: str, approver: User) -> DocumentRecord:
    record = get_document(doc_id)
    if not can_approve(approver, record.department):
        raise PermissionError("This account cannot approve this department's documents")
    if record.status == "current":
        return record
    if record.status != "pending":
        raise ValueError("Only pending documents can be approved")
    _index_chunks(get_chunks(doc_id))
    with registry.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        # Recheck status after indexing; approval must not resurrect a superseded version.
        fresh = registry.document(db, doc_id)
        if fresh.status == "current":
            return fresh
        if fresh.status != "pending":
            raise ValueError("Document status changed during approval")
        record = registry.activate(db, doc_id, approver.user_id, _now())
    _log_event(approver, "approve", {"doc_id": doc_id})
    return record


def get_document(doc_id: str) -> DocumentRecord:
    with registry.connection() as db:
        return registry.document(db, doc_id)


def get_chunks(doc_id: str) -> list[Chunk]:
    with registry.connection() as db:
        return registry.chunks(db, doc_id)


def _visible_record(user: User, doc: DocumentRecord) -> bool:
    return can_read(user, doc)


def list_documents(user: User) -> list[DocumentRecord]:
    with registry.connection() as db:
        return [doc for doc in registry.documents(db) if _visible_record(user, doc)]


def list_versions(family_id: str, user: User) -> list[DocumentRecord]:
    return sorted((d for d in list_documents(user) if d.family_id == family_id),
                  key=lambda d: d.version_id, reverse=True)


def searchable_doc_ids(user: User, include_superseded: bool = False) -> list[str]:
    statuses = {"current", "unknown"}
    if include_superseded:
        statuses.add("superseded")
    return [doc.doc_id for doc in list_documents(user) if doc.status in statuses]
