"""The reference and the access code that an applicant receives."""

import base64
import hashlib
import hmac
import secrets
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from pydantic import SecretStr

# Without characters that are easily confused: 0 and O, 1, I and L, U and V
_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"

# Argon2id with the smallest settings OWASP recommends. More would protect a weak password, but the
# code is random, and a public endpoint should not need much memory for each request.
_HASHER = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)


def new_reference() -> str:
    """Return a random reference. The database refuses one that is taken."""
    text = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    return f"GBX-{text[:4]}-{text[4:]}"


def access_code(secret: SecretStr, idempotency_key: UUID, reference: str) -> str:
    """Compute the access code, with 160 bits, from the secret of the service and the request.

    Repeating a request therefore gives the same code, although only its hash is stored. The
    database and the secret together are not enough to compute it, because the key is not stored.
    """
    # The audit chain uses the same secret. Its messages start with a brace or a hash, never this.
    message = f"access-code:{idempotency_key}:{reference}".encode()
    digest = hmac.digest(secret.get_secret_value().encode(), message, "sha256")
    return base64.b32encode(digest[:20]).decode()


def hash_access_code(code: str) -> str:
    return _HASHER.hash(code)


# Stands in for the hash of a reference that does not exist. No code of the service matches it.
_NO_APPLICATION = hash_access_code("")


def check_access_code(code: str, stored_hash: str | None) -> bool:
    """Compare a code with the stored hash. Without a hash, it is wrong and takes as long."""
    try:
        _HASHER.verify(stored_hash or _NO_APPLICATION, code)
    except VerifyMismatchError:
        return False
    return stored_hash is not None


def hash_idempotency_key(key: UUID) -> str:
    """A plain hash is enough, because a random key cannot be guessed."""
    return hashlib.sha256(key.bytes).hexdigest()
