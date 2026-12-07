"""Demo users. There are no passwords: the 'Log in as' picker in the app is the only source of identity,
which is enough to demonstrate the access rules but is NOT real authentication."""
from policyqa.schemas import User

_USERS = [
    User(user_id="hr_employee", name="Hana Rao", department="HR", role="employee"),
    User(user_id="hr_head", name="Harish Menon", department="HR", role="head"),
    User(user_id="finance_employee", name="Farah Khan", department="Finance", role="employee"),
    User(user_id="finance_head", name="Farid Shah", department="Finance", role="head"),
    User(user_id="legal_employee", name="Leela Nair", department="Legal", role="employee"),
    User(user_id="legal_head", name="Lakshman Iyer", department="Legal", role="head"),
    User(user_id="it_employee", name="Ishaan Bose", department="IT", role="employee"),
    User(user_id="it_head", name="Indira Patel", department="IT", role="head"),
    User(user_id="operations_employee", name="Omar Gupta", department="Operations", role="employee"),
    User(user_id="operations_head", name="Olivia Mehta", department="Operations", role="head"),
    User(user_id="admin", name="Aditi Kulkarni", department="General", role="admin"),
]


def list_users() -> list[User]:
    return list(_USERS)


def get_user(user_id: str) -> User:
    for user in _USERS:
        if user.user_id == user_id:
            return user
    raise KeyError(f"unknown user: {user_id}")
