"""Give users new random passwords.

    python scripts/reset_passwords.py              every user
    python scripts/reset_passwords.py hr_employee  only the users named
    python scripts/reset_passwords.py --simple     easy test passwords: <user_id>123, e.g. admin123

The salted hashes are written into data/app_users.csv (committed). The plain
passwords are printed once and saved to data/demo_passwords.csv, which git
ignores, so you can hand them out. Run it again to replace them.
"""
import csv
import secrets
import string
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from policyqa import config  # noqa: E402
from policyqa.auth import hash_password  # noqa: E402

ALPHABET = string.ascii_letters + string.digits
HANDOUT = ROOT / "data" / "demo_passwords.csv"


def new_password(length: int = 12) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def main(only: list[str], simple: bool = False) -> None:
    with open(config.USERS_CSV, encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        fields, rows = reader.fieldnames, list(reader)
    unknown = set(only) - {r["user_id"] for r in rows}
    if unknown:
        sys.exit(f"Unknown user IDs: {', '.join(sorted(unknown))}")

    issued = {}
    for row in rows:
        if not only or row["user_id"] in only:
            issued[row["user_id"]] = f"{row['user_id']}123" if simple else new_password()
            row["password_hash"] = hash_password(issued[row["user_id"]])

    with open(config.USERS_CSV, "w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    # Keep earlier handout lines for users not reset this time.
    handout = {}
    if HANDOUT.exists():
        with open(HANDOUT, encoding="utf-8", newline="") as stream:
            handout = {r["user_id"]: r for r in csv.DictReader(stream)}
    for row in rows:
        if row["user_id"] in issued:
            handout[row["user_id"]] = {"user_id": row["user_id"], "name": row["name"],
                                       "department": row["department"], "role": row["role"],
                                       "password": issued[row["user_id"]]}
    with open(HANDOUT, "w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["user_id", "name", "department", "role", "password"])
        writer.writeheader()
        writer.writerows(handout[r["user_id"]] for r in rows if r["user_id"] in handout)
    HANDOUT.chmod(0o600)

    print(f"{'User ID':22} {'Department':11} {'Role':9} Password")
    for row in rows:
        if row["user_id"] in issued:
            print(f"{row['user_id']:22} {row['department']:11} {row['role']:9} {issued[row['user_id']]}")
    print(f"\nHashes saved in {config.USERS_CSV}. Plain passwords saved in {HANDOUT} (not committed).")


if __name__ == "__main__":
    args = sys.argv[1:]
    main([a for a in args if a != "--simple"], simple="--simple" in args)
