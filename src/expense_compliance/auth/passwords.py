"""Password hashing with argon2.

Not bcrypt: bcrypt reads only the first 72 bytes of a password.
"""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """False on a wrong password or an invalid hash. Never raises."""
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


# Checked against for unknown usernames, so they take as long as a wrong password.
DUMMY_HASH = hash_password("no user has this password")
