"""Let an applicant sign in, and tell the other endpoints who is asking."""

import hmac
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from http import HTTPStatus
from typing import Annotated, Any

import jwt
from fastapi import APIRouter, Depends, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy.orm import Session

from glassbox.api.access import check_access_code
from glassbox.api.problems import Problem, ProblemError
from glassbox.api.service import CurrentService
from glassbox.store import get_access_code_hash

LIFETIME = timedelta(minutes=15)

_ALGORITHM = "HS256"


class Role(StrEnum):
    """Who holds a token. Nothing issues one to the staff before M6."""

    APPLICANT = "applicant"
    OFFICER = "officer"
    AUDITOR = "auditor"
    ADMIN = "admin"  # Manages users and sees no case


router = APIRouter(prefix="/v1/auth")


class ApplicantCredentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The limits also make pydantic refuse text that cannot be encoded, such as half an emoji.
    reference: str = Field(max_length=64, examples=["GBX-7K2M-9QPD"])
    access_code: str = Field(max_length=64, repr=False)


class ApplicantToken(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(description="Send it as `Authorization: Bearer <token>`")
    expires_in: int = Field(description="Seconds until the token stops working")


@dataclass(frozen=True)
class Applicant:
    """Somebody who signed in for one application."""

    reference: str

    def require(self, reference: str) -> None:
        """Refuse any other application, in the same words as one that does not exist."""
        if not self.opens(reference):
            raise no_such_application()

    def opens(self, reference: str) -> bool:
        return reference == self.reference


@dataclass(frozen=True)
class Staff:
    """Somebody who may see the details of every case."""

    name: str
    role: Role


def no_such_application() -> ProblemError:
    detail = "There is no application with this reference that you can open."
    return ProblemError(HTTPStatus.NOT_FOUND, "application_not_found", detail)


@router.post(
    "/applicant",
    summary="Sign in with a reference and an access code",
    responses={
        401: {"model": Problem, "description": "The reference or the access code is wrong"},
        422: {"model": Problem, "description": "Fields are missing or wrong"},
        503: {"model": Problem, "description": "The database is unavailable"},
    },
)
def sign_in_applicant(
    credentials: ApplicantCredentials, service: CurrentService, response: Response
) -> ApplicantToken:
    """Exchange both for a token that opens this one application for a short time."""
    response.headers["Cache-Control"] = "no-store"
    with Session(service.engine) as session:
        stored_hash = get_access_code_hash(session, credentials.reference)
    if not check_access_code(credentials.access_code, stored_hash):
        raise _unauthorized("sign_in_failed", "The reference or the access code is wrong.")
    return ApplicantToken(
        token=create_token(service.audit_key, credentials.reference, datetime.now(UTC)),
        expires_in=int(LIFETIME.total_seconds()),
    )


def create_token(
    secret: SecretStr, subject: str, now: datetime, role: Role = Role.APPLICANT
) -> str:
    claims = {"sub": subject, "role": role.value, "iat": now, "exp": now + LIFETIME}
    return jwt.encode(claims, _signing_key(secret), algorithm=_ALGORITHM)


def _signing_key(secret: SecretStr) -> bytes:
    """Derive a key for tokens only, so that no signature is also valid in the audit chain."""
    return hmac.digest(secret.get_secret_value().encode(), b"token-signing-key", "sha256")


Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]


def _get_applicant(service: CurrentService, credentials: Credentials) -> Applicant:
    subject, role = _read_token(service.audit_key, credentials)
    if role != Role.APPLICANT:
        raise _not_signed_in()
    return Applicant(subject)


def _get_reader(service: CurrentService, credentials: Credentials) -> Applicant | Staff:
    """Accept the applicant and the staff who look at cases, and nobody else."""
    subject, role = _read_token(service.audit_key, credentials)
    if role == Role.APPLICANT:
        return Applicant(subject)
    if role in (Role.OFFICER, Role.AUDITOR):
        return Staff(subject, Role(role))
    raise _not_signed_in()


CurrentApplicant = Annotated[Applicant, Depends(_get_applicant)]
CurrentReader = Annotated[Applicant | Staff, Depends(_get_reader)]


def _read_token(
    audit_key: SecretStr, credentials: HTTPAuthorizationCredentials | None
) -> tuple[str, str]:
    """Return who the token was issued to, and the role it carries."""
    try:
        claims: dict[str, Any] = jwt.decode(
            credentials.credentials if credentials else "",
            _signing_key(audit_key),
            algorithms=[_ALGORITHM],
            options={"require": ["sub", "role", "iat", "exp"]},
        )
    except jwt.InvalidTokenError:
        raise _not_signed_in() from None
    return claims["sub"], claims["role"]


def _not_signed_in() -> ProblemError:
    minutes = int(LIFETIME.total_seconds() / 60)
    detail = f"Sign in with your reference and access code. It lasts {minutes} minutes."
    return _unauthorized("not_signed_in", detail)


def _unauthorized(code: str, detail: str) -> ProblemError:
    headers = {"WWW-Authenticate": "Bearer"}
    return ProblemError(HTTPStatus.UNAUTHORIZED, code, detail, headers=headers)
