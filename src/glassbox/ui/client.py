"""Calls to the HTTP API, and what each answer means for the applicant."""

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import datetime
from http import HTTPStatus
from typing import Any, Literal
from urllib.parse import quote
from uuid import UUID

import httpx2
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

# The service waits up to five seconds for its database.
_TIMEOUT = httpx2.Timeout(20, connect=5)


class Month(BaseModel):
    bill: float
    payment: float
    months_late: float


class History(BaseModel):
    current_limit: float
    months: list[Month]


class Account(BaseModel):
    """An invented account that an application can name."""

    account_id: str
    history: History


_ACCOUNTS = TypeAdapter(list[Account])


class Receipt(BaseModel):
    """The application is stored."""

    reference: str
    access_code: str = Field(repr=False)
    status: Literal["approved", "in_review"]


class Reason(BaseModel):
    text: str


class Change(BaseModel):
    before: float = Field(alias="from")
    to: float


class Changes(BaseModel):
    """What would have been different. Everything else stays as it was."""

    latest_payment: Change | None = None
    months_late: Change | None = None


class Alternative(BaseModel):
    changes: Changes


class Explanation(BaseModel):
    """Why an application was not approved, in one language."""

    decided_because: str | None = None
    reasons: list[Reason]
    alternatives: list[Alternative]
    search: str


class Contest(BaseModel):
    """The request for a second look."""

    state: Literal["waiting", "overturned", "upheld"]
    made_at: datetime


class StatusView(BaseModel):
    reference: str
    status: Literal["approved", "in_review", "not_approved"]
    decision_id: UUID
    contest: Contest | None = None


@dataclass(frozen=True)
class DecisionView:
    """What the applicant asked to see."""

    reference: str
    status: Literal["approved", "in_review", "not_approved"]
    # In every language, so that a switch needs neither the token nor the service again. Empty
    # unless the application was not approved, and also when the reasons cannot be shown now.
    explanations: Mapping[str, Explanation] = field(default_factory=dict)
    contest: Contest | None = None


@dataclass(frozen=True)
class Refused:
    """Nothing was stored, because these fields are wrong. Maps each field to the first code."""

    fields: Mapping[str, str]


@dataclass(frozen=True)
class NotSaved:
    """The service is down, and certainly did not store the application."""


@dataclass(frozen=True)
class Unsure:
    """The answer got lost. The application may be stored."""


@dataclass(frozen=True)
class SignInFailed:
    """The reference or the access code is wrong."""


@dataclass(frozen=True)
class Unavailable:
    """What was asked for cannot be shown now."""


class _FieldProblem(BaseModel):
    field: str
    code: str


class _Problem(BaseModel):
    code: str
    errors: list[_FieldProblem]


class _Token(BaseModel):
    token: str = Field(repr=False)


def connect(api_url: str) -> AbstractContextManager[httpx2.Client]:
    # Without the proxy of the environment, which often cannot reach a service on this machine
    return httpx2.Client(base_url=api_url, timeout=_TIMEOUT, trust_env=False)


def fetch_accounts(http: httpx2.Client) -> list[Account] | Unavailable:
    try:
        return _ACCOUNTS.validate_json(http.get("/v1/sample-accounts").content)
    except (httpx2.TransportError, ValidationError):
        return Unavailable()


def submit(
    http: httpx2.Client, application: Mapping[str, Any], key: str
) -> Receipt | Refused | NotSaved | Unsure:
    """Send an application. Sending it again with the same key never stores a second one."""
    try:
        answer = http.post(
            "/v1/applications", json=dict(application), headers={"Idempotency-Key": key}
        )
    except (httpx2.ConnectError, httpx2.ConnectTimeout):
        return NotSaved()  # The request never left.
    except httpx2.TransportError:
        return Unsure()
    try:
        if answer.status_code == HTTPStatus.CREATED:
            return Receipt.model_validate_json(answer.content)
        problem = _Problem.model_validate_json(answer.content)
    except ValidationError:
        return Unsure()
    match problem.code:
        case "invalid_request":
            return _refused(problem)
        case "database_unavailable":
            return NotSaved()
        case _:
            return Unsure()


def fetch_decision(
    http: httpx2.Client, credentials: Mapping[str, str], languages: Sequence[str]
) -> DecisionView | Refused | SignInFailed | Unavailable:
    """Sign in, read the status and the explanation. The token is not kept."""
    try:
        headers = _sign_in(http, credentials)
        if not isinstance(headers, dict):
            return headers
        view = _fetch_status(http, credentials, headers)
    except (httpx2.TransportError, ValidationError):
        return Unavailable()
    explanations: Mapping[str, Explanation] = {}
    if view.status == "not_approved":
        explanations = _fetch_explanations(http, view.decision_id, headers, languages)
    return DecisionView(view.reference, view.status, explanations, view.contest)


def contest(http: httpx2.Client, credentials: Mapping[str, str], statement: str) -> bool:
    """Ask for a second look. Return whether it is certain that the request is stored.

    Asking again is safe: the service keeps one request for each decision.
    """
    try:
        headers = _sign_in(http, credentials)
        if not isinstance(headers, dict):
            return False
        case = _fetch_status(http, credentials, headers).decision_id
        path = f"/v1/decisions/{case}/contest"
        answer = http.post(path, json={"statement": statement}, headers=headers)
        if answer.status_code == HTTPStatus.CREATED:
            return True
        return _Problem.model_validate_json(answer.content).code == "already_contested"
    except (httpx2.TransportError, ValidationError):
        return False


def _sign_in(
    http: httpx2.Client, credentials: Mapping[str, str]
) -> dict[str, str] | Refused | SignInFailed | Unavailable:
    """Return the header that opens this one application."""
    answer = http.post("/v1/auth/applicant", json=dict(credentials))
    if answer.status_code != HTTPStatus.OK:
        problem = _Problem.model_validate_json(answer.content)
        match problem.code:
            case "invalid_request":
                return _refused(problem)
            case "sign_in_failed":
                return SignInFailed()
            case _:
                return Unavailable()
    token = _Token.model_validate_json(answer.content).token
    return {"Authorization": f"Bearer {token}"}


def _fetch_status(
    http: httpx2.Client, credentials: Mapping[str, str], headers: Mapping[str, str]
) -> StatusView:
    path = f"/v1/applications/{quote(credentials['reference'], safe='')}"
    return StatusView.model_validate_json(http.get(path, headers=headers).content)


def _fetch_explanations(
    http: httpx2.Client, decision_id: UUID, headers: Mapping[str, str], languages: Sequence[str]
) -> Mapping[str, Explanation]:
    """Return all languages or none. The outcome is worth showing without them."""
    path = f"/v1/decisions/{decision_id}/explanation"
    try:
        return {
            language: Explanation.model_validate_json(
                http.get(path, params={"lang": language}, headers=headers).content
            )
            for language in languages
        }
    except (httpx2.TransportError, ValidationError):
        return {}


def _refused(problem: _Problem) -> Refused:
    fields: dict[str, str] = {}
    for entry in problem.errors:
        fields.setdefault(entry.field, entry.code)
    return Refused(fields)
