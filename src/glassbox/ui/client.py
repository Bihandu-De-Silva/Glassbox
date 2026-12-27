"""Calls to the HTTP API, and what each answer means for the applicant."""

from collections.abc import Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any, Literal
from urllib.parse import quote

import httpx2
from pydantic import BaseModel, Field, ValidationError

# The service waits up to five seconds for its database.
_TIMEOUT = httpx2.Timeout(20, connect=5)


class Receipt(BaseModel):
    """The application is stored."""

    reference: str
    access_code: str = Field(repr=False)
    status: Literal["approved", "in_review"]


class StatusView(BaseModel):
    reference: str
    status: Literal["approved", "in_review", "not_approved"]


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
    """The status cannot be shown now."""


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


def fetch_status(
    http: httpx2.Client, credentials: Mapping[str, str]
) -> StatusView | Refused | SignInFailed | Unavailable:
    """Sign in and read the status. The token is not kept."""
    try:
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
        answer = http.get(
            f"/v1/applications/{quote(credentials['reference'], safe='')}",
            headers={"Authorization": f"Bearer {token}"},
        )
        return StatusView.model_validate_json(answer.content)
    except (httpx2.TransportError, ValidationError):
        return Unavailable()


def _refused(problem: _Problem) -> Refused:
    fields: dict[str, str] = {}
    for entry in problem.errors:
        fields.setdefault(entry.field, entry.code)
    return Refused(fields)
