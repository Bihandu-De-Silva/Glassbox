"""Let applicants and staff sign in."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from glassbox.api.access import check_access_code
from glassbox.api.problems import Problem
from glassbox.api.service import CurrentService
from glassbox.api.staff import Password, check_password
from glassbox.api.tokens import LIFETIME, STAFF_LIFETIME, create_token, unauthorized
from glassbox.domain import Role
from glassbox.store import get_access_code_hash, get_staff_account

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


class StaffCredentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: Annotated[str, Field(max_length=64, examples=["jonas.weber"])]
    password: Annotated[Password, Field(repr=False)]


class StaffToken(ApplicantToken):
    username: str
    role: Role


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
        raise unauthorized("sign_in_failed", "The reference or the access code is wrong.")
    return ApplicantToken(
        token=create_token(service.audit_key, credentials.reference, datetime.now(UTC)),
        expires_in=int(LIFETIME.total_seconds()),
    )


@router.post(
    "/staff",
    summary="Sign in with a staff account",
    responses={
        401: {"model": Problem, "description": "The username or the password is wrong"},
        422: {"model": Problem, "description": "Fields are missing or wrong"},
        503: {"model": Problem, "description": "The database is unavailable"},
    },
)
def sign_in_staff(
    credentials: StaffCredentials, service: CurrentService, response: Response
) -> StaffToken:
    """Exchange a username and a password for a token that works for 30 minutes.

    An unknown name, a wrong password and a disabled account get the same answer.
    """
    response.headers["Cache-Control"] = "no-store"
    with Session(service.engine) as session:
        account = get_staff_account(session, credentials.username)
    usable = account and not account.disabled and (service.demo or not account.demo)
    # Checked first and in every case, so that the time does not tell which names exist.
    correct = check_password(credentials.password, account.password_hash if account else None)
    if account is None or not usable or not correct:
        raise unauthorized("sign_in_failed", "The username or the password is wrong.")
    return StaffToken(
        token=create_token(
            service.audit_key,
            account.username,
            datetime.now(UTC),
            account.role,
            account.token_version,
        ),
        expires_in=int(STAFF_LIFETIME.total_seconds()),
        username=account.username,
        role=account.role,
    )
