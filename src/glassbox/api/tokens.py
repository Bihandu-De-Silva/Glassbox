"""Signed tokens that say who somebody is, for a short time."""

import hmac
from dataclasses import dataclass
from datetime import datetime, timedelta
from http import HTTPStatus

import jwt
from pydantic import SecretStr

from glassbox.api.problems import ProblemError
from glassbox.domain import Role

LIFETIME = timedelta(minutes=15)
STAFF_LIFETIME = timedelta(minutes=30)

_ALGORITHM = "HS256"


@dataclass(frozen=True)
class Claims:
    subject: str
    role: Role
    version: int  # Which password of the account it belongs to. Unused for an applicant.


def create_token(
    secret: SecretStr, subject: str, now: datetime, role: Role = Role.APPLICANT, version: int = 1
) -> str:
    lifetime = LIFETIME if role is Role.APPLICANT else STAFF_LIFETIME
    claims = {"sub": subject, "role": role.value, "ver": version, "iat": now, "exp": now + lifetime}
    return jwt.encode(claims, signing_key(secret), algorithm=_ALGORITHM)


def read_token(secret: SecretStr, token: str) -> Claims:
    """Return what the token says, or refuse it."""
    try:
        claims = jwt.decode(
            token,
            signing_key(secret),
            algorithms=[_ALGORITHM],
            options={"require": ["sub", "role", "ver", "iat", "exp"]},
        )
        return Claims(claims["sub"], Role(claims["role"]), claims["ver"])
    except (jwt.InvalidTokenError, ValueError):
        raise not_signed_in() from None


def signing_key(secret: SecretStr, purpose: bytes = b"token-signing-key") -> bytes:
    """Derive a key for one purpose, so that no signature is also valid in the audit chain."""
    return hmac.digest(secret.get_secret_value().encode(), purpose, "sha256")


def not_signed_in() -> ProblemError:
    detail = "Sign in first, or again. Each sign-in ends after a short time."
    return unauthorized("not_signed_in", detail)


def unauthorized(code: str, detail: str) -> ProblemError:
    headers = {"WWW-Authenticate": "Bearer"}
    return ProblemError(HTTPStatus.UNAUTHORIZED, code, detail, headers=headers)
