"""Manage staff accounts, for the endpoints of an administrator and for the command line."""

from collections.abc import Mapping
from datetime import UTC, datetime
from http import HTTPStatus
from types import MappingProxyType
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Path, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from glassbox.api.permissions import CurrentStaff
from glassbox.api.problems import Problem, ProblemError
from glassbox.api.service import CurrentService
from glassbox.audit import append
from glassbox.config import Environment
from glassbox.domain import STAFF_ROLES, Role, StaffAccount, Username
from glassbox.store import (
    SqlAuditLog,
    add_staff_account,
    get_staff_account,
    list_staff_accounts,
    update_staff_account,
)

# The defaults of the library follow RFC 9106. They cost more than those for the access codes,
# because a person chooses a password and it can be guessed.
_HASHER = PasswordHasher()
_NO_ACCOUNT = _HASHER.hash("")  # No password is empty, so this fits nobody.

Password = Annotated[str, Field(min_length=12, max_length=128)]

# Known to everybody who reads this file, and therefore refused outside the demo.
DEMO_PASSWORD = "glassbox-demo"  # noqa: S105
DEMO_ACCOUNTS: Mapping[str, Role] = MappingProxyType(
    {
        "officer.one": Role.OFFICER,
        "officer.two": Role.OFFICER,
        "auditor": Role.AUDITOR,
        "admin": Role.ADMIN,
    }
)


class StaffError(ValueError):
    """The account cannot be created or changed. The message says why."""


def check_password(password: str, stored_hash: str | None) -> bool:
    """Compare a password with the stored hash. Without a hash it is wrong and takes as long."""
    try:
        _HASHER.verify(stored_hash or _NO_ACCOUNT, password)
    except VerifyMismatchError:
        return False
    return stored_hash is not None


def create_account(
    engine: Engine,
    key: SecretStr,
    username: str,
    role: Role,
    password: str,
    *,
    by: str,
    demo: bool = False,
) -> None:
    account = StaffAccount(
        username=username, role=role, password_hash=_HASHER.hash(password), demo=demo
    )
    try:
        with Session(engine) as session, session.begin():
            add_staff_account(session, account, created_at=datetime.now(UTC))
            _record(session, key, "staff_created", account, by)
    except IntegrityError:
        raise StaffError(f"{username}: this name is taken") from None


def disable_account(engine: Engine, key: SecretStr, username: str, *, by: str) -> None:
    """Lock an account at once. It stays, because the records name it."""
    _change(engine, key, username, {"disabled": True}, "staff_disabled", by)


def reset_password(
    engine: Engine, key: SecretStr, username: str, password: str, *, by: str
) -> None:
    """Set a new password, end every sign-in, and unlock the account if it was disabled."""
    change: dict[str, object] = {
        "password_hash": _HASHER.hash(password),
        "disabled": False,
        "demo": False,
    }
    _change(engine, key, username, change, "staff_password_reset", by)


def create_demo_accounts(engine: Engine, key: SecretStr, environment: Environment) -> None:
    """Create the accounts of the demo that are missing."""
    if environment is not Environment.DEMO:
        raise StaffError("demo accounts have a public password, so they need GLASSBOX_ENV=demo")
    with Session(engine) as session:
        existing = {account.username for account in list_staff_accounts(session)}
    for username, role in DEMO_ACCOUNTS.items():
        if username not in existing:
            create_account(engine, key, username, role, DEMO_PASSWORD, by="demo", demo=True)


def _change(
    engine: Engine,
    key: SecretStr,
    username: str,
    change: dict[str, object],
    event_type: str,
    by: str,
) -> None:
    with Session(engine) as session, session.begin():
        account = get_staff_account(session, username)
        if account is None:
            raise StaffError(f"{username}: no such account")
        changed = StaffAccount.model_validate(
            account.model_dump() | change | {"token_version": account.token_version + 1}
        )
        update_staff_account(session, changed)
        _record(session, key, event_type, changed, by)


def _record(
    session: Session, key: SecretStr, event_type: str, account: StaffAccount, by: str
) -> None:
    append(
        SqlAuditLog(session),
        key,
        event_type=event_type,
        payload={"username": account.username, "role": account.role, "by": by},
        occurred_at=datetime.now(UTC),
    )


# What an administrator can do over HTTP

router = APIRouter(prefix="/v1/users")

_ANSWERS: dict[int | str, dict[str, object]] = {
    401: {"model": Problem, "description": "The token is missing, wrong or expired"},
    403: {"model": Problem, "description": "Only an administrator may do this"},
    503: {"model": Problem, "description": "The database is unavailable"},
}
_CHANGE_ANSWERS: dict[int | str, dict[str, object]] = _ANSWERS | {
    404: {"model": Problem, "description": "There is no such account"},
    422: {"model": Problem, "description": "Fields are missing or wrong"},
}


class StaffView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str
    role: Role
    disabled: bool


class NewStaff(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: Username
    role: Role
    password: Annotated[Password, Field(repr=False)]

    @field_validator("role")
    @classmethod
    def _is_a_staff_role(cls, role: Role) -> Role:
        if role not in STAFF_ROLES:
            raise ValueError("an applicant has no staff account")
        return role


class NewPassword(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: Annotated[Password, Field(repr=False)]


Name = Annotated[str, Path(max_length=64)]


@router.get("", summary="See all staff accounts", responses=_ANSWERS)
def list_staff(_: CurrentStaff, service: CurrentService) -> list[StaffView]:
    with Session(service.engine) as session:
        accounts = list_staff_accounts(session)
    return [
        StaffView(username=one.username, role=one.role, disabled=one.disabled) for one in accounts
    ]


@router.post(
    "",
    status_code=HTTPStatus.CREATED,
    summary="Create a staff account",
    responses=_ANSWERS
    | {
        409: {"model": Problem, "description": "The name is taken"},
        422: {"model": Problem, "description": "Fields are missing or wrong"},
    },
)
def create_staff(new: NewStaff, admin: CurrentStaff, service: CurrentService) -> StaffView:
    try:
        create_account(
            service.engine, service.audit_key, new.username, new.role, new.password, by=admin.name
        )
    except StaffError as error:
        raise ProblemError(HTTPStatus.CONFLICT, "username_taken", f"{error}.") from None
    return StaffView(username=new.username, role=new.role, disabled=False)


@router.post(
    "/{username}/disable",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Lock a staff account",
    responses=_CHANGE_ANSWERS,
)
def disable_staff(username: Name, admin: CurrentStaff, service: CurrentService) -> Response:
    """Lock it at once, also for somebody who is signed in."""
    try:
        disable_account(service.engine, service.audit_key, username, by=admin.name)
    except StaffError:
        raise _no_such_account() from None
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.post(
    "/{username}/password",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Set a new password",
    responses=_CHANGE_ANSWERS,
)
def set_password(
    username: Name, new: NewPassword, admin: CurrentStaff, service: CurrentService
) -> Response:
    """Set it, end every sign-in of this account, and unlock it."""
    try:
        reset_password(service.engine, service.audit_key, username, new.password, by=admin.name)
    except StaffError:
        raise _no_such_account() from None
    return Response(status_code=HTTPStatus.NO_CONTENT)


def _no_such_account() -> ProblemError:
    detail = "There is no staff account with this name."
    return ProblemError(HTTPStatus.NOT_FOUND, "account_not_found", detail)
