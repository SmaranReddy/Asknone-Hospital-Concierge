"""Password hashing for the demo's user ID and password sign-in (ADR-025): Argon2id in the standard PHC text form, each hash with its own salt.

Uses `cryptography`, which Authlib already brings. A plaintext password exists only while somebody signs in, and once, on the screen of whoever
created an account.
"""
import os
import secrets
import threading

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

COST = {"iterations": 2, "lanes": 1, "memory_cost": 19456}         # OWASP's Argon2id recommendation: 19 MiB, 2 passes, 1 lane
MIN_LENGTH, MAX_LENGTH = 10, 200
LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"                        # nothing that is easily misread when copied from a screen
_slots = threading.BoundedSemaphore(4)                              # a burst of sign-ins must not take all memory


def hash_password(password: str) -> str:
    if not MIN_LENGTH <= len(password) <= MAX_LENGTH:
        raise ValueError(f"a password needs {MIN_LENGTH} to {MAX_LENGTH} characters")
    with _slots:
        return Argon2id(salt=os.urandom(16), length=32, **COST).derive_phc_encoded(password.encode())


def matches(password: str, stored) -> bool:
    """Takes the same time when there is no stored hash, so that the time does not tell which IDs exist."""
    with _slots:
        try:
            Argon2id.verify_phc_encoded(str(password)[:MAX_LENGTH].encode(), stored or _NOBODY)
        except (InvalidKey, ValueError):
            return False
    return stored is not None


def new_password() -> str:
    """About 79 bits, in groups that can be read out."""
    return "-".join("".join(secrets.choice(LETTERS) for _ in range(4)) for _ in range(4))


_NOBODY = hash_password(secrets.token_urlsafe(24))
