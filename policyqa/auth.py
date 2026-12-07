"""Password hashing and login.

Passwords are stored only as salted PBKDF2-SHA256 hashes in data/app_users.csv:
    pbkdf2_sha256$<iterations>$<salt hex>$<hash hex>
"""
import hashlib
import hmac
import secrets

from policyqa.schemas import User
from policyqa.users import get_user, password_hash

ITERATIONS = 200_000
_DUMMY = None  # used so unknown user IDs take as long as wrong passwords


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt, expected = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                     bytes.fromhex(salt), int(iterations))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), expected)


def authenticate(user_id: str, password: str) -> User | None:
    """The user if the password matches, otherwise None. Never says which part was wrong."""
    global _DUMMY
    stored = password_hash(user_id.strip())
    if not stored or not password:
        if _DUMMY is None:
            _DUMMY = hash_password(secrets.token_hex(8))
        check_password(password or "x", _DUMMY)  # same work as a real check
        return None
    if not check_password(password, stored):
        return None
    return get_user(user_id.strip())
