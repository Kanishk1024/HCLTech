"""The employee database: who can log in, and which departments each person can read.

Stored in storage/users.db, filled from data/users.csv (synthetic people) the first time it is used.
Passwords are never stored, only salted scrypt hashes. Demo password: <employee ID>@Demo2026

    python -m policyqa.users                       # show everyone and their access
    python -m policyqa.users grant  E1005 Legal    # let E1005 also read Legal documents
    python -m policyqa.users revoke E1005 Legal
    python -m policyqa.users password E1005        # set a private password (you are prompted)

Deleting storage/ (Person 1's seed script does this) rebuilds the database from the CSV.
"""
import getpass
import hashlib
import hmac
import os
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from data.user_fixtures import DEPARTMENTS, load_users
from policyqa import config
from policyqa.schemas import User

MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15

SCHEMA = """
CREATE TABLE IF NOT EXISTS employees (
    user_id        TEXT PRIMARY KEY,             -- employee ID, e.g. E1004
    name           TEXT NOT NULL,
    role           TEXT NOT NULL,                -- employee | head | admin
    department     TEXT NOT NULL,                -- home department
    account_status TEXT NOT NULL,                -- active | flagged | disabled
    password_hash  TEXT NOT NULL,
    failed_logins  INTEGER NOT NULL DEFAULT 0,
    locked_until   TEXT
);
CREATE TABLE IF NOT EXISTS employee_access (     -- one row per department a person may read
    user_id    TEXT NOT NULL REFERENCES employees(user_id),
    department TEXT NOT NULL,
    PRIMARY KEY (user_id, department)
);
"""


def demo_password(user_id: str) -> str:
    return f"{user_id}@Demo2026"


# ------------------------------------------------------------------ password hashing
def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)


def _hash(password: str) -> str:
    salt = os.urandom(16)                        # a different salt per person
    return f"{salt.hex()}${_scrypt(password, salt).hex()}"


def _matches(password: str, stored: str) -> bool:
    salt, expected = stored.split("$")
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)).hex(), expected)


# ------------------------------------------------------------------ database
@contextmanager
def _db():
    config.USERS_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.USERS_DB)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        if conn.execute("SELECT COUNT(*) FROM employees").fetchone()[0] == 0:
            _seed(conn)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _seed(conn: sqlite3.Connection) -> None:
    for u in load_users():
        conn.execute("INSERT INTO employees (user_id, name, role, department, account_status, password_hash) "
                     "VALUES (?,?,?,?,?,?)",
                     (u.user_id, u.name, u.role, u.department, u.account_status, _hash(demo_password(u.user_id))))
        conn.executemany("INSERT INTO employee_access VALUES (?,?)",
                         [(u.user_id, d) for d in u.readable_departments])
    conn.commit()


def _to_user(conn: sqlite3.Connection, row: sqlite3.Row) -> User:
    access = [r["department"] for r in conn.execute(
        "SELECT department FROM employee_access WHERE user_id = ? ORDER BY department", (row["user_id"],))]
    return User(user_id=row["user_id"], name=row["name"], role=row["role"], department=row["department"],
                account_status=row["account_status"], readable_departments=access)


# ------------------------------------------------------------------ used by the app and the evaluation
def list_users() -> list[User]:
    with _db() as conn:
        return [_to_user(conn, r) for r in conn.execute("SELECT * FROM employees ORDER BY user_id").fetchall()]


def get_user(user_id: str) -> User:
    with _db() as conn:
        row = conn.execute("SELECT * FROM employees WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            raise KeyError(f"unknown user: {user_id}")
        return _to_user(conn, row)


def authenticate(user_id: str, password: str, now: datetime | None = None) -> User | None:
    """The user if the login is good, otherwise None. The caller is never told why it failed."""
    now = now or datetime.now(timezone.utc)
    with _db() as conn:
        row = conn.execute("SELECT * FROM employees WHERE user_id = ?", (user_id,)).fetchone()
        if row is None or row["account_status"] != "active":
            return None
        if row["locked_until"] and now < datetime.fromisoformat(row["locked_until"]):
            return None
        if not _matches(password, row["password_hash"]):
            failed = row["failed_logins"] + 1
            locked = (now + timedelta(minutes=LOCKOUT_MINUTES)).isoformat() if failed >= MAX_FAILED_LOGINS else None
            conn.execute("UPDATE employees SET failed_logins = ?, locked_until = ? WHERE user_id = ?",
                         (0 if locked else failed, locked, user_id))
            return None
        conn.execute("UPDATE employees SET failed_logins = 0, locked_until = NULL WHERE user_id = ?", (user_id,))
        return _to_user(conn, row)


# ------------------------------------------------------------------ changing access
def grant_access(user_id: str, department: str) -> None:
    if department not in DEPARTMENTS:
        raise ValueError(f"unknown department: {department}")
    get_user(user_id)                            # raises KeyError for an unknown employee
    with _db() as conn:
        conn.execute("INSERT OR IGNORE INTO employee_access VALUES (?,?)", (user_id, department))


def revoke_access(user_id: str, department: str) -> None:
    user = get_user(user_id)
    if department in (user.department, "General"):
        raise ValueError("home department and General access cannot be revoked")
    with _db() as conn:
        conn.execute("DELETE FROM employee_access WHERE user_id = ? AND department = ?", (user_id, department))


def set_password(user_id: str, password: str) -> None:
    """Replace the guessable demo password with a private one. Also lifts a lockout."""
    get_user(user_id)
    if len(password) < 8:
        raise ValueError("Use at least 8 characters")
    with _db() as conn:
        conn.execute("UPDATE employees SET password_hash = ?, failed_logins = 0, locked_until = NULL "
                     "WHERE user_id = ?", (_hash(password), user_id))


def main(argv: list[str]) -> None:
    if len(argv) == 2 and argv[0] == "password":
        set_password(argv[1], getpass.getpass(f"New password for {argv[1]}: "))   # typed, never shown
        print("Password changed.")
        return
    if len(argv) == 3 and argv[0] in ("grant", "revoke"):
        (grant_access if argv[0] == "grant" else revoke_access)(argv[1], argv[2])
    print(f"{'ID':10}{'Name':36}{'Role':10}{'Home':12}{'Status':10}Can also read")
    for u in list_users():
        extra = [d for d in u.readable_departments if d not in (u.department, "General")]
        print(f"{u.user_id:10}{u.name:36}{u.role:10}{u.department:12}{u.account_status:10}{', '.join(extra) or '-'}")


if __name__ == "__main__":
    main(sys.argv[1:])
