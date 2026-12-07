"""The app's users, read from data/app_users.csv (config.USERS_CSV).

Each row has user_id, name, department, role and a salted password hash. Identity
comes only from logging in with that user's password (policyqa/auth.py), never from
anything typed into a question.
"""
import csv

from policyqa import config
from policyqa.schemas import User


def _rows() -> list[dict]:
    with open(config.USERS_CSV, encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def list_users() -> list[User]:
    return [User(user_id=r["user_id"], name=r["name"], department=r["department"], role=r["role"])
            for r in _rows()]


def get_user(user_id: str) -> User:
    for user in list_users():
        if user.user_id == user_id:
            return user
    raise KeyError(f"unknown user: {user_id}")


def password_hash(user_id: str) -> str:
    """The stored hash for a user, or "" if the user is unknown or has no password yet."""
    for row in _rows():
        if row["user_id"] == user_id:
            return row.get("password_hash") or ""
    return ""
