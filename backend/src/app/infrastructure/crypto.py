"""Small, boring cryptography helpers. Boring is the goal: no home-made algorithms.

* ``new_token``: unguessable random tokens (refresh tokens, reset links, invitations).
* ``hash_token``: how such tokens are STORED. We keep only an HMAC-SHA256 of the token, keyed
  with a server-side "pepper". If the database leaks, the attacker gets hashes they cannot use
  and cannot check guesses against without the pepper. (Passwords are different: they are
  low-entropy, so they use the deliberately slow Argon2id, see ``identity/passwords.py``.)
* ``SecretBox``: reversible encryption for secrets we must read back later (MFA seeds, Meta
  tokens). Fernet = AES-128-CBC + HMAC-SHA256 with a timestamp; ``MultiFernet`` allows key
  rotation: encrypt with the newest key, decrypt with any listed key.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.core.config import get_settings
from app.core.errors import AppError


class DecryptionError(AppError):
    code = "DECRYPTION_FAILED"


def new_token(num_bytes: int = 32) -> str:
    """URL-safe random token. 32 bytes = 256 bits: guessing is not a realistic attack."""
    return secrets.token_urlsafe(num_bytes)


def hash_token(token: str, pepper: str) -> str:
    """Deterministic keyed hash (hex), so the database can look the token up by its hash."""
    return hmac.new(pepper.encode(), token.encode(), hashlib.sha256).hexdigest()


def constant_time_equals(left: str, right: str) -> bool:
    """Compare secrets without leaking, through timing, how many leading characters match."""
    return hmac.compare_digest(left.encode(), right.encode())


class SecretBox:
    def __init__(self, keys: str) -> None:
        key_list = [key.strip() for key in keys.split(",") if key.strip()]
        if not key_list:
            msg = "ENCRYPTION_KEYS must contain at least one Fernet key"
            raise ValueError(msg)
        self._fernet = MultiFernet([Fernet(key.encode()) for key in key_list])

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode()).decode()
        except InvalidToken as exc:
            raise DecryptionError from exc

    def rotate(self, ciphertext: str) -> str:
        """Re-encrypt with the newest key (used by a future key-rotation job)."""
        return self._fernet.rotate(ciphertext.encode()).decode()


@lru_cache
def get_secret_box() -> SecretBox:
    return SecretBox(get_settings().encryption_keys.get_secret_value())
