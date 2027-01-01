"""Who may call which endpoint, and who is calling.

Every request passes `authorize` before its endpoint runs. An endpoint that is missing from this
table is refused, so a forgotten line locks people out and never lets somebody in.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from http import HTTPStatus
from typing import Annotated

from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPBearer
from sqlalchemy.orm import Session

from glassbox.api.problems import ProblemError
from glassbox.api.service import Service
from glassbox.api.tokens import not_signed_in, read_token
from glassbox.domain import Role
from glassbox.store import get_staff_account

ANYBODY: frozenset[Role] = frozenset()  # Also without signing in
_APPLICANT = frozenset({Role.APPLICANT})
_OFFICER = frozenset({Role.OFFICER})
_AUDITOR = frozenset({Role.AUDITOR})
_ADMIN = frozenset({Role.ADMIN})

PERMISSIONS: Mapping[tuple[str, str], frozenset[Role]] = {
    ("GET", "/healthz"): ANYBODY,
    ("GET", "/readyz"): ANYBODY,
    ("GET", "/v1/sample-accounts"): ANYBODY,
    ("POST", "/v1/applications"): ANYBODY,
    ("POST", "/v1/auth/applicant"): ANYBODY,
    ("POST", "/v1/auth/staff"): ANYBODY,
    ("GET", "/v1/applications/{reference}"): _APPLICANT,
    ("GET", "/v1/decisions/{decision_id}/explanation"): _APPLICANT | _OFFICER | _AUDITOR,
    ("POST", "/v1/decisions/{decision_id}/contest"): _APPLICANT,
    ("GET", "/v1/reviews"): _OFFICER,
    ("GET", "/v1/reviews/{decision_id}"): _OFFICER,
    ("POST", "/v1/reviews/{decision_id}/preliminary"): _OFFICER,
    ("POST", "/v1/reviews/{decision_id}/decision"): _OFFICER,
    ("GET", "/v1/audit/decisions"): _AUDITOR,
    ("GET", "/v1/audit/decisions/{decision_id}"): _AUDITOR,
    ("POST", "/v1/audit/decisions/{decision_id}/replay"): _AUDITOR,
    ("GET", "/v1/audit/verify"): _AUDITOR,
    ("GET", "/v1/model"): _AUDITOR,
    ("GET", "/v1/oversight"): _AUDITOR,
    ("GET", "/v1/oversight/mine"): _OFFICER,
    ("GET", "/v1/operations/auto-approval"): _OFFICER | _AUDITOR | _ADMIN,
    ("GET", "/v1/users"): _ADMIN,
    ("POST", "/v1/users"): _ADMIN,
    ("POST", "/v1/users/{username}/disable"): _ADMIN,
    ("POST", "/v1/users/{username}/password"): _ADMIN,
}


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
    """Somebody who signed in with a staff account."""

    name: str
    role: Role


def no_such_application() -> ProblemError:
    detail = "There is no application with this reference that you can open."
    return ProblemError(HTTPStatus.NOT_FOUND, "application_not_found", detail)


async def authorize(request: Request) -> None:
    """Refuse the request unless the table allows it, and note who is calling."""
    allowed = PERMISSIONS.get((request.method, request.scope["route"].path))
    if allowed is None:
        raise _not_permitted()
    if allowed is ANYBODY:  # Without a thread, so that the health check answers when all are busy
        return
    request.state.person = await run_in_threadpool(_identify, request, allowed)


def _identify(request: Request, allowed: frozenset[Role]) -> Applicant | Staff:
    service: Service = request.app.state.service
    kind, _, token = request.headers.get("Authorization", "").partition(" ")
    claims = read_token(service.audit_key, token if kind.lower() == "bearer" else "")
    if claims.role is Role.APPLICANT:
        person: Applicant | Staff = Applicant(claims.subject)
    else:
        person = _staff(service, claims.subject, claims.role, claims.version)
    if claims.role not in allowed:
        raise _not_permitted()
    return person


def _staff(service: Service, name: str, role: Role, version: int) -> Staff:
    """Look the account up at each request, so that a disabled one is locked out at once."""
    with Session(service.engine) as session:
        account = get_staff_account(session, name)
    if (
        account is None
        or account.disabled
        or (account.demo and not service.demo)
        or (account.role, account.token_version) != (role, version)
    ):
        raise not_signed_in()
    return Staff(name, role)


# Only for the description of the API, which then offers a field for the token
_Token = Annotated[object, Depends(HTTPBearer(auto_error=False))]


def _get_person(request: Request, _: _Token) -> Applicant | Staff:
    person: Applicant | Staff = request.state.person
    return person


def _get_applicant(person: Annotated[Applicant | Staff, Depends(_get_person)]) -> Applicant:
    if not isinstance(person, Applicant):
        raise _not_permitted()
    return person


def _get_staff(person: Annotated[Applicant | Staff, Depends(_get_person)]) -> Staff:
    if not isinstance(person, Staff):
        raise _not_permitted()
    return person


CurrentApplicant = Annotated[Applicant, Depends(_get_applicant)]
CurrentStaff = Annotated[Staff, Depends(_get_staff)]
CurrentReader = Annotated[Applicant | Staff, Depends(_get_person)]


def _not_permitted() -> ProblemError:
    return ProblemError(HTTPStatus.FORBIDDEN, "not_permitted", "Your account may not do this.")
