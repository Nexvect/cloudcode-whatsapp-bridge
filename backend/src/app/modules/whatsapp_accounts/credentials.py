"""Token vault (spec section 8.3).

A customer's Business Integration System User token can send messages as that business. It
is stored ONLY as Fernet ciphertext (AES-128-CBC + HMAC-SHA256), with the key outside the
database (``ENCRYPTION_KEYS``). A database dump alone does not reveal any token.

``token_for()`` is the only way to get the plaintext, and only the Meta client receives it,
for one operation. No schema has a token field, so no API response can leak one (a test
checks this). Disconnecting "shreds" the credential by deleting the ciphertext.
"""

from __future__ import annotations

from app.core.time import utcnow
from app.infrastructure.crypto import SecretBox
from app.infrastructure.meta import TokenGrant, TokenInfo
from app.modules.whatsapp_accounts.exceptions import CredentialMissingError
from app.modules.whatsapp_accounts.models import MetaConnection


class CredentialVault:
    def __init__(self, box: SecretBox) -> None:
        self._box = box

    def store(self, connection: MetaConnection, grant: TokenGrant, info: TokenInfo) -> None:
        connection.token_ciphertext = self._box.encrypt(grant.access_token)
        connection.token_type = info.type or grant.token_type
        connection.granted_scopes = sorted(info.scopes)
        connection.token_issued_at = utcnow()
        connection.token_expires_at = info.expires_at_datetime
        connection.token_last_validated_at = utcnow()

    def token_for(self, connection: MetaConnection) -> str:
        if not connection.token_ciphertext:
            raise CredentialMissingError
        return self._box.decrypt(connection.token_ciphertext)

    def has_token(self, connection: MetaConnection) -> bool:
        return bool(connection.token_ciphertext)

    def shred(self, connection: MetaConnection) -> None:
        connection.token_ciphertext = None
        connection.token_expires_at = None

    def encrypt(self, value: str) -> str:
        return self._box.encrypt(value)

    def decrypt(self, value: str) -> str:
        return self._box.decrypt(value)
