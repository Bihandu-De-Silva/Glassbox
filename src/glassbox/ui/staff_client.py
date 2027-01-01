"""Calls to the HTTP API for the staff."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import httpx2
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from glassbox.ui.client import Alternative, History, Reason


class Session(BaseModel):
    """Who is signed in. Kept on the machine of the pages, never in the browser."""

    username: str
    role: str
    token: str = Field(repr=False)


class WaitingCase(BaseModel):
    decision_id: UUID
    reference: str
    stage: str
    lane: str
    flags: list[str]
    waiting_since: datetime


class Result(BaseModel):
    """What somebody decided about a case."""

    stage: str
    verdict: str
    decided_by: str
    decided_at: datetime
    category: str
    rationale: str


class Application(BaseModel):
    account_id: str
    requested_limit: float


class Contribution(BaseModel):
    feature: str
    log_odds: float


class Assessment(BaseModel):
    """What the model says about a case."""

    reasons: list[Reason]
    alternatives: list[Alternative]
    search: str
    contributions: list[Contribution]
    latest_status_decides: bool


class Case(BaseModel):
    decision_id: UUID
    reference: str
    stage: str
    lane: str
    flags: list[str]
    waiting_since: datetime
    application: Application | None
    history: History | None
    statement: str | None
    preliminary_needed: bool
    preliminary: str | None
    probability: float | None
    assessment: Assessment | None
    results: list[Result]
    opened: str = Field(repr=False)


@dataclass(frozen=True)
class Failed:
    """No useful answer. `code` is the one of the service, or `unavailable`."""

    code: str
    result: Result | None = None  # With `case_decided`: what a colleague decided


class _Problem(BaseModel):
    code: str
    result: Result | None = None


def sign_in(http: httpx2.Client, username: str, password: str) -> Session | Failed:
    body = {"username": username, "password": password}
    return _call(http, "POST", "/v1/auth/staff", Session, json=body)


def fetch_queue(
    http: httpx2.Client, session: Session, filters: Mapping[str, str]
) -> list[WaitingCase] | Failed:
    return _call(http, "GET", "/v1/reviews", list[WaitingCase], session, params=dict(filters))


def open_case(
    http: httpx2.Client, session: Session, decision_id: UUID, language: str
) -> Case | Failed:
    path = f"/v1/reviews/{decision_id}"
    return _call(http, "GET", path, Case, session, params={"lang": language})


def send_view(
    http: httpx2.Client, session: Session, case: Case, verdict: str, language: str
) -> Case | Failed:
    path = f"/v1/reviews/{case.decision_id}/preliminary"
    body = {"verdict": verdict, "opened": case.opened}
    return _call(http, "POST", path, Case, session, json=body, params={"lang": language})


def send_decision(
    http: httpx2.Client, session: Session, case: Case, decision: Mapping[str, str]
) -> Result | Failed:
    path = f"/v1/reviews/{case.decision_id}/decision"
    return _call(http, "POST", path, Result, session, json={**decision, "opened": case.opened})


def _call[T](
    http: httpx2.Client,
    method: str,
    path: str,
    kind: type[T],
    session: Session | None = None,
    **request: Any,
) -> T | Failed:
    """Send a request and read the answer. Nothing here raises."""
    headers = {"Authorization": f"Bearer {session.token}"} if session else {}
    try:
        answer = http.request(method, path, headers=headers, **request)
        if answer.is_success:
            return TypeAdapter(kind).validate_json(answer.content)
        problem = _Problem.model_validate_json(answer.content)
    except (httpx2.TransportError, ValidationError):
        return Failed("unavailable")
    return Failed(problem.code, problem.result)
