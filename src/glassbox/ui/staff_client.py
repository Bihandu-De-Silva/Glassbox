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


class DecisionLine(BaseModel):
    decision_id: UUID
    reference: str
    lane: str
    state: str
    created_at: datetime


class Event(BaseModel):
    sequence: int
    type: str
    occurred_at: datetime


class Action(BaseModel):
    """What an officer thought or decided."""

    stage: str
    kind: str
    officer: str
    verdict: str
    category: str | None
    rationale: str | None
    seconds: float


class ContestRecord(BaseModel):
    statement: str


class Record(BaseModel):
    """Everything that is kept about one decision."""

    decision_id: UUID
    reference: str
    created_at: datetime
    state: str
    lane: str
    probability: float
    flags: list[str]
    bundle_id: str
    policy_version: str
    application: Application | None
    history: History | None
    explanation: Assessment | None
    actions: list[Action]
    contest: ContestRecord | None
    events: list[Event]


class Difference(BaseModel):
    aspect: str
    recorded: str | None
    computed: str | None


class Replay(BaseModel):
    outcome: str
    obstacle: str | None
    differences: list[Difference]
    replayed_at: datetime


class BrokenEntry(BaseModel):
    sequence: int
    reason: str


class ChainCheck(BaseModel):
    passed: bool
    checked: int
    last_hash: str | None
    broken: BrokenEntry | None


class Interval(BaseModel):
    value: float
    low: float
    high: float


class LaneShare(BaseModel):
    lane: str
    share: float
    default_rate: Interval | None


class Step(BaseModel):
    predicted: float
    observed: Interval
    rows: int


class Group(BaseModel):
    name: str
    rows: int
    metrics: dict[str, Interval] | None  # Missing when the group is too small


class Comparison(BaseModel):
    attribute: str
    groups: list[Group]


class Measurement(BaseModel):
    rows: int
    comparisons: list[Comparison]


class FairnessCheck(BaseModel):
    check: str
    attribute: str
    groups: list[str]
    value: Interval | None
    limit: float
    result: str


class Fairness(BaseModel):
    measurement: Measurement
    checks: list[FairnessCheck]


class Model(BaseModel):
    """The active model, as it was measured before it was promoted."""

    bundle_id: str
    policy_version: str
    source: str
    rows: int
    promoted_at: datetime
    rationale: str
    warnings_accepted_because: str | None
    performance: dict[str, Interval]
    gain_over_logistic_regression: dict[str, Interval]
    lanes: list[LaneShare]
    approve_below: float
    propose_decline_from: float
    reliability: list[Step]
    fairness: Fairness


class AutoApproval(BaseModel):
    paused: bool
    reason: str | None
    since: datetime | None


class Figures(BaseModel):
    """How people decided. A figure is missing when too few cases are behind it."""

    cases: int
    proposals: int
    override_rate: float | None
    median_seconds: float | None
    first_views: int
    agreement: float | None


class LaneFigures(BaseModel):
    lane: str
    figures: Figures


class MonthFigures(BaseModel):
    month: str
    figures: Figures


class GroupFigures(BaseModel):
    group: str
    figures: Figures


class LongRow(BaseModel):
    officer: str
    confirmed: int


class Oversight(BaseModel):
    total: Figures
    by_lane: list[LaneFigures]
    by_month: list[MonthFigures]
    by_group: list[GroupFigures] | None
    long_rows: list[LongRow]


class OwnOversight(BaseModel):
    figures: Figures
    confirmed_in_a_row: int
    warn_after: int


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


def find_decisions(
    http: httpx2.Client, session: Session, reference: str
) -> list[DecisionLine] | Failed:
    params = {"reference": reference} if reference else {}
    return _call(http, "GET", "/v1/audit/decisions", list[DecisionLine], session, params=params)


def fetch_record(
    http: httpx2.Client, session: Session, decision_id: UUID, language: str
) -> Record | Failed:
    path = f"/v1/audit/decisions/{decision_id}"
    return _call(http, "GET", path, Record, session, params={"lang": language})


def replay(http: httpx2.Client, session: Session, decision_id: UUID) -> Replay | Failed:
    return _call(http, "POST", f"/v1/audit/decisions/{decision_id}/replay", Replay, session)


def check_log(http: httpx2.Client, session: Session) -> ChainCheck | Failed:
    return _call(http, "GET", "/v1/audit/verify", ChainCheck, session)


def fetch_model(http: httpx2.Client, session: Session) -> Model | Failed:
    return _call(http, "GET", "/v1/model", Model, session)


def fetch_auto_approval(http: httpx2.Client, session: Session) -> AutoApproval | Failed:
    return _call(http, "GET", "/v1/operations/auto-approval", AutoApproval, session)


def fetch_oversight(http: httpx2.Client, session: Session) -> Oversight | Failed:
    return _call(http, "GET", "/v1/oversight", Oversight, session)


def fetch_own_oversight(http: httpx2.Client, session: Session) -> OwnOversight | Failed:
    return _call(http, "GET", "/v1/oversight/mine", OwnOversight, session)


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
