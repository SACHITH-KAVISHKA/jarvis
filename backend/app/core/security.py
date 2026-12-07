"""Security primitives.

Phase 1 runs in single-user dev mode, but password hashing is implemented so
that real authentication can be added later without touching the data model.

- Passwords are hashed with bcrypt (via passlib). Plaintext is never stored.
- Password hashes are never returned through the API (see schemas).
"""
from __future__ import annotations

from passlib.context import CryptContext

_pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    return _pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    if not hashed:
        return False
    return _pwd_context.verify(plain, hashed)
