"""Password hashing with Argon2id (the OWASP-recommended algorithm, winner of the Password
Hashing Competition).

Why slow on purpose? Passwords are low-entropy (people choose them), so an attacker with a
leaked hash would try billions of guesses. Argon2id makes every guess cost real time AND memory,
which also defeats GPUs. The salt is random per password and stored inside the hash string.
"""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.errors import ValidationFailedError

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128  # long enough for passphrases, short enough to stop DoS via hashing

_hasher = PasswordHasher()  # library defaults follow RFC 9106 recommendations

# Verifying against this when the email is unknown makes "no such user" take as long as
# "wrong password". Otherwise response time would reveal which emails have accounts.
_DUMMY_HASH = _hasher.hash("timing-equaliser-not-a-real-password")


class WeakPasswordError(ValidationFailedError):
    code = "PASSWORD_POLICY"


def validate_new_password(password: str, *, email: str) -> None:
    """NIST SP 800-63B style: length matters most; no arbitrary 'one symbol' rules."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise WeakPasswordError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise WeakPasswordError(f"Password must be at most {MAX_PASSWORD_LENGTH} characters.")
    if password.strip().lower() == email.lower():
        raise WeakPasswordError("Password must not be your email address.")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """Constant-ish time check. Pass ``None`` for unknown users: we still do the work."""
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """True when the hash used older/weaker parameters: re-hash at the next successful login."""
    return _hasher.check_needs_rehash(password_hash)
