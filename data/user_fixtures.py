"""Validated synthetic users for tests/seeding; does not replace Person 4's users.py."""
import csv
from pathlib import Path

from policyqa.schemas import User

DEPARTMENTS = ("General", "HR", "Finance", "Legal", "IT", "Operations")


def load_users(path: Path | None = None) -> list[User]:
    path = path or Path(__file__).with_name("users.csv")
    users = []
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        expected = {"user_id", "name", "role", "primary_department", "account_status", *DEPARTMENTS}
        if set(reader.fieldnames or []) != expected:
            raise ValueError("User CSV header does not match the documented fixture schema")
        for row in reader:
            if not row["user_id"] or any(row[d] not in ("0", "1") for d in DEPARTMENTS):
                raise ValueError("Each user needs an ID and binary department flags")
            user = User(user_id=row["user_id"], name=row["name"], role=row["role"],
                        department=row["primary_department"], account_status=row["account_status"],
                        readable_departments=[d for d in DEPARTMENTS if row[d] == "1"])
            if any(u.user_id == user.user_id for u in users):
                raise ValueError("Duplicate user ID")
            users.append(user)
    return users
