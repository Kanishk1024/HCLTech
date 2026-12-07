"""SQLite persistence. The API owns authorization; this module is internal."""
from contextlib import contextmanager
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


def documents(db) -> list[DocumentRecord]:
    return [DocumentRecord(**dict(row)) for row in db.execute("SELECT * FROM documents ORDER BY doc_id")]


def document(db, doc_id: str) -> DocumentRecord:
    row = db.execute("SELECT * FROM documents WHERE doc_id = ?", (doc_id,)).fetchone()
    if row is None:
        raise KeyError(f"Unknown document ID: {doc_id}")
    return DocumentRecord(**dict(row))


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
