"""SQLite persistence. The API owns authorization; this module is internal."""
from contextlib import contextmanager
from datetime import date
import sqlite3

from policyqa import config
from policyqa.schemas import Chunk, DocumentRecord

DOCUMENT_COLUMNS = tuple(DocumentRecord.model_fields)


@contextmanager
def connection():
    config.REGISTRY_DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(config.REGISTRY_DB, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("CREATE TABLE IF NOT EXISTS documents (" + ", ".join(
        f"{name} TEXT NOT NULL" + (" PRIMARY KEY" if name == "doc_id" else "")
        for name in DOCUMENT_COLUMNS
    ) + ")")
    # A registry created before versions and dates existed gets the new columns.
    have = {row["name"] for row in db.execute("PRAGMA table_info(documents)")}
    for name, default in (("version_id", "1"), ("valid_from", ""), ("valid_until", "")):
        if name not in have:
            db.execute(f"ALTER TABLE documents ADD COLUMN {name} TEXT NOT NULL DEFAULT '{default}'")
    db.execute("""CREATE TABLE IF NOT EXISTS chunks (
        chunk_id TEXT PRIMARY KEY, doc_id TEXT NOT NULL REFERENCES documents(doc_id),
        section TEXT NOT NULL, page INTEGER NOT NULL, text TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS document_family ON documents(family_id)")
    db.execute("CREATE INDEX IF NOT EXISTS chunk_document ON chunks(doc_id)")
    db.commit()
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def today() -> str:
    return date.today().isoformat()


def check_validity(valid_from: str, valid_until: str) -> None:
    for value in (valid_from, valid_until):
        if value and date.fromisoformat(value).isoformat() != value:
            raise ValueError("Dates must be written as YYYY-MM-DD")
    if valid_from and valid_until and valid_until < valid_from:
        raise ValueError("'Available until' cannot be before 'available from'")


def with_live_status(records: list[DocumentRecord], on: str) -> list[DocumentRecord]:
    """Work out each document's status for the given day. Worked out on every read, so a
    scheduled version takes over (and an expired one stops) without anyone doing anything.

    Per policy, the latest version is the highest version_id that has already started.
    Older versions are superseded for good, even if the latest one later expires.
    """
    latest: dict[str, int] = {}
    for d in records:
        if d.status != "pending" and d.valid_from <= on:
            latest[d.family_id] = max(latest.get(d.family_id, 0), d.version_id)
    result = []
    for d in records:
        if d.status == "pending":
            status = "pending"
        elif d.valid_from > on:
            status = "scheduled"
        elif d.valid_until and d.valid_until < on:
            status = "expired"
        elif d.version_id < latest[d.family_id]:
            status = "superseded"
        elif d.status in ("current", "unknown"):     # live: keep what intake decided
            status = d.status
        else:                                        # live again after being marked superseded
            status = "current" if d.effective_date or d.version_label else "unknown"
        result.append(d.model_copy(update={"status": status}))
    return result


def documents(db) -> list[DocumentRecord]:
    rows = db.execute("SELECT * FROM documents ORDER BY doc_id")
    return with_live_status([DocumentRecord(**dict(row)) for row in rows], today())


def document(db, doc_id: str) -> DocumentRecord:
    found = next((d for d in documents(db) if d.doc_id == doc_id), None)
    if found is None:
        raise KeyError(f"Unknown document ID: {doc_id}")
    return found


def chunks(db, doc_id: str) -> list[Chunk]:
    document(db, doc_id)
    return [Chunk(**dict(row)) for row in db.execute(
        "SELECT * FROM chunks WHERE doc_id = ? ORDER BY CAST(substr(chunk_id, instr(chunk_id, '#') + 1) AS INTEGER)",
        (doc_id,))]


def save(db, record: DocumentRecord, items: list[Chunk]) -> None:
    db.execute("INSERT INTO documents (" + ",".join(DOCUMENT_COLUMNS) + ") VALUES (" +
               ",".join("?" for _ in DOCUMENT_COLUMNS) + ")", tuple(record.model_dump().values()))
    db.executemany("INSERT INTO chunks VALUES (?, ?, ?, ?, ?)",
                   [(c.chunk_id, c.doc_id, c.section, c.page, c.text) for c in items])


def activate(db, doc_id: str, approver_id: str, timestamp: str) -> DocumentRecord:
    target = document(db, doc_id)
    db.execute("""UPDATE documents SET status = 'superseded'
        WHERE family_id = ? AND doc_id != ? AND status IN ('current', 'unknown')""",
               (target.family_id, doc_id))
    db.execute("UPDATE documents SET status = 'current', approved_by = ?, approved_at = ? WHERE doc_id = ?",
               (approver_id, timestamp, doc_id))
    return document(db, doc_id)
