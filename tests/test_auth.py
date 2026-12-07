import csv

import pytest

from policyqa import auth, config
from policyqa.users import list_users


def test_hash_is_salted_and_checks():
    first, second = auth.hash_password("secret-1"), auth.hash_password("secret-1")
    assert first != second and first.startswith("pbkdf2_sha256$")
    assert auth.check_password("secret-1", first)
    assert not auth.check_password("secret-2", first)
    assert not auth.check_password("secret-1", "not-a-hash")


def test_every_user_in_the_real_file_has_a_hash_and_no_plain_password():
    with open(config.USERS_CSV, encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert set(rows[0]) == {"user_id", "name", "department", "role", "password_hash"}
    assert len(rows) == len(list_users()) and all(r["password_hash"].startswith("pbkdf2_sha256$") for r in rows)
    assert sum(r["role"] == "admin" for r in rows) == 1


@pytest.fixture
def users_file(tmp_path, monkeypatch):
    path = tmp_path / "users.csv"
    with open(path, "w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["user_id", "name", "department", "role", "password_hash"])
        writer.writerow(["hr_employee", "Hana", "HR", "employee", auth.hash_password("hr-pass")])
        writer.writerow(["no_password", "Nia", "IT", "employee", ""])
    monkeypatch.setattr(config, "USERS_CSV", path)


def test_authenticate(users_file):
    user = auth.authenticate("hr_employee", "hr-pass")
    assert user.user_id == "hr_employee" and user.department == "HR"
    assert auth.authenticate(" hr_employee ", "hr-pass").user_id == "hr_employee"
    assert auth.authenticate("hr_employee", "wrong") is None
    assert auth.authenticate("hr_employee", "") is None
    assert auth.authenticate("nobody", "hr-pass") is None
    assert auth.authenticate("no_password", "") is None


def test_reset_script_writes_hashes_and_handout(users_file, tmp_path, monkeypatch):
    from scripts import reset_passwords
    handout = tmp_path / "handout.csv"
    monkeypatch.setattr(reset_passwords, "HANDOUT", handout)
    reset_passwords.main(["no_password"])
    with open(handout, encoding="utf-8", newline="") as stream:
        issued = {r["user_id"]: r["password"] for r in csv.DictReader(stream)}
    assert list(issued) == ["no_password"] and len(issued["no_password"]) == 12
    assert auth.authenticate("no_password", issued["no_password"]).user_id == "no_password"
    assert auth.authenticate("hr_employee", "hr-pass")          # untouched user keeps their password
    assert issued["no_password"] not in config.USERS_CSV.read_text()
