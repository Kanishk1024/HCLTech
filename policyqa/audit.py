"""Audit log and feedback (FR-08, and the log side of FR-07).

Rules:
  * Passage text and quotes are NEVER stored here, only chunk IDs. To show a passage, the app fetches
    it with get_chunks() and checks can_read() first.
  * The answer text IS stored and may contain restricted facts, so the audit log (answers, events and
    feedback) can be read only by the administrator. Users can still rate their own answers.
  * Reproducing an answer needs: the question, the chunk IDs, the document's file hash (in the registry),
    the model name, the prompt version, and temperature 0.
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from policyqa import config
from policyqa.schemas import AnswerResult, User

SCHEMA = """
CREATE TABLE IF NOT EXISTS answers (
    log_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp      TEXT NOT NULL,
    user_id        TEXT NOT NULL,
    department     TEXT NOT NULL,
    role           TEXT NOT NULL,
    question       TEXT NOT NULL,
    decision       TEXT NOT NULL,
    answer         TEXT NOT NULL,
    retrieved      TEXT NOT NULL,      -- JSON: [{chunk_id, doc_id, score, rank}]
    citations      TEXT NOT NULL,      -- JSON: [{chunk_id, doc_id, title, version_label, section, page}]
    warnings       TEXT NOT NULL,      -- JSON: [str]
    model          TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    latency_ms     INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    user_id   TEXT NOT NULL,
    event     TEXT NOT NULL,
    detail    TEXT NOT NULL            -- JSON
);
CREATE TABLE IF NOT EXISTS feedback (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    log_id      INTEGER NOT NULL REFERENCES answers(log_id),
    reviewer_id TEXT NOT NULL,
    rating      TEXT NOT NULL CHECK (rating IN ('up', 'down')),
    comment     TEXT NOT NULL,
    timestamp   TEXT NOT NULL
);
"""


@contextmanager
def _db():
    """Open the audit database (path read at call time), commit, and always close."""
    config.AUDIT_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.AUDIT_DB)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _answer_row(row: sqlite3.Row) -> dict:
    out = dict(row)
    for key in ("retrieved", "citations", "warnings"):
        out[key] = json.loads(out[key])
    return out


# ------------------------------------------------------------------ writing
def log_answer(user: User, question: str, result: AnswerResult) -> int:
    """One row per question. Returns the log_id."""
    retrieved = [{"chunk_id": p.chunk.chunk_id, "doc_id": p.chunk.doc_id,
                  "score": round(p.score, 4), "rank": p.rank} for p in result.passages]
    citations, seen = [], set()
    for claim in result.claims:
        for c in claim.citations:
            if c.chunk_id in seen:
                continue
            seen.add(c.chunk_id)
            # no quote and no passage text on purpose
            citations.append({"chunk_id": c.chunk_id, "doc_id": c.doc_id, "title": c.title,
                              "version_label": c.version_label, "section": c.section, "page": c.page})
    with _db() as conn:
        cur = conn.execute(
            "INSERT INTO answers (timestamp, user_id, department, role, question, decision, answer, retrieved, "
            "citations, warnings, model, prompt_version, latency_ms) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (_now(), user.user_id, user.department, user.role, question, result.decision, result.answer,
             json.dumps(retrieved), json.dumps(citations), json.dumps(result.warnings),
             result.model, result.prompt_version, result.latency_ms))
        return cur.lastrowid


def log_event(user: User, event: str, detail: dict) -> None:
    """Uploads, approvals, refused uploads, comparisons."""
    with _db() as conn:
        conn.execute("INSERT INTO events (timestamp, user_id, event, detail) VALUES (?,?,?,?)",
                     (_now(), user.user_id, event, json.dumps(detail)))


def save_feedback(log_id: int, rating: str, comment: str, reviewer: User) -> None:
    """Attach feedback to an answer. Only the person who asked, or the administrator, may review it."""
    if rating not in ("up", "down"):
        raise ValueError("rating must be 'up' or 'down'")
    with _db() as conn:
        row = conn.execute("SELECT user_id FROM answers WHERE log_id = ?", (log_id,)).fetchone()
        if row is None:
            raise ValueError(f"unknown log_id: {log_id}")
        if reviewer.role != "admin" and row["user_id"] != reviewer.user_id:
            raise PermissionError("you can only give feedback on your own answers")
        conn.execute("INSERT INTO feedback (log_id, reviewer_id, rating, comment, timestamp) VALUES (?,?,?,?,?)",
                     (log_id, reviewer.user_id, rating, comment or "", _now()))


# ------------------------------------------------------------------ reading (administrator only)
def _is_admin(viewer: User) -> bool:
    return viewer.role == "admin" and getattr(viewer, "account_status", "active") == "active"


def list_answers(viewer: User, user_id: str | None = None, decisions: list[str] | None = None,
                 limit: int = 500) -> list[dict]:
    """Newest first. Only an active administrator may read the audit log; anyone else gets []."""
    if not _is_admin(viewer):
        return []
    sql, args = "SELECT * FROM answers", []
    where = []
    if user_id:
        where.append("user_id = ?"); args.append(user_id)
    if decisions:
        where.append(f"decision IN ({','.join('?' * len(decisions))})"); args += list(decisions)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY log_id DESC LIMIT ?"
    with _db() as conn:
        return [_answer_row(r) for r in conn.execute(sql, args + [limit]).fetchall()]


def get_answer(log_id: int, viewer: User) -> dict | None:
    """None if the row does not exist OR the viewer may not see it (existence is not revealed)."""
    with _db() as conn:
        row = conn.execute("SELECT * FROM answers WHERE log_id = ?", (log_id,)).fetchone()
    if row is None or not _is_admin(viewer):
        return None
    return _answer_row(row)


def get_feedback(log_id: int, viewer: User) -> list[dict]:
    if get_answer(log_id, viewer) is None:
        return []
    with _db() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT reviewer_id, rating, comment, timestamp FROM feedback WHERE log_id = ? ORDER BY id", (log_id,))]


def list_events(viewer: User, limit: int = 500) -> list[dict]:
    if not _is_admin(viewer):
        return []
    sql, args = "SELECT * FROM events", []
    sql += " ORDER BY id DESC LIMIT ?"
    with _db() as conn:
        out = []
        for r in conn.execute(sql, args + [limit]).fetchall():
            d = dict(r); d["detail"] = json.loads(d["detail"]); out.append(d)
        return out
