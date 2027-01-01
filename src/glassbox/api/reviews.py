"""Let officers work through the cases that need a person."""

from collections.abc import Sequence
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from glassbox.api.cases import (
    CaseMovedError,
    is_waiting,
    must_give_view,
    own_view,
    stage_of,
    take_step,
    view_needed,
)
from glassbox.api.explanations import StaffExplanation, explain_to_staff
from glassbox.api.oversight import warn_if_needed
from glassbox.api.permissions import CurrentStaff
from glassbox.api.problems import FieldProblem, Problem, ProblemError, invalid_request
from glassbox.api.service import CurrentService, Service
from glassbox.api.tokens import signing_key
from glassbox.audit import append
from glassbox.config import Language
from glassbox.domain import (
    AccountHistory,
    ActionKind,
    Application,
    CaseState,
    Category,
    ContestState,
    Decision,
    Lane,
    Rationale,
    ReviewAction,
    ScoreFlag,
    Stage,
    Verdict,
)
from glassbox.policy import Action
from glassbox.store import (
    SqlAuditLog,
    add_review_action,
    close_contest,
    get_account_history,
    get_application,
    get_contest,
    get_decision_by_id,
    get_review_actions,
    list_waiting,
)

router = APIRouter(prefix="/v1/reviews")

# Which step of the case follows from what the officer says
_STEPS = {
    (Stage.FIRST, Verdict.APPROVE): Action.APPROVE,
    (Stage.FIRST, Verdict.DECLINE): Action.DECLINE,
    (Stage.CONTEST, Verdict.APPROVE): Action.OVERTURN,
    (Stage.CONTEST, Verdict.DECLINE): Action.UPHOLD,
}


class WaitingCase(BaseModel):
    """One line of the queue. It says nothing about how high the risk is within the lane."""

    model_config = ConfigDict(extra="forbid")

    decision_id: UUID
    reference: str
    stage: Stage
    lane: Lane
    flags: list[ScoreFlag]
    waiting_since: datetime


class ReviewResult(BaseModel):
    """What somebody has decided."""

    model_config = ConfigDict(extra="forbid")

    stage: Stage
    verdict: Verdict
    decided_by: str
    decided_at: datetime
    category: Category
    rationale: str


class CaseView(BaseModel):
    """Everything about one case that this officer may see now."""

    model_config = ConfigDict(extra="forbid")

    decision_id: UUID
    reference: str
    stage: Stage
    state: CaseState
    lane: Lane
    flags: list[ScoreFlag]
    waiting_since: datetime
    application: Application | None = Field(description="Missing once it has been erased")
    history: AccountHistory | None
    statement: str | None = Field(description="What the applicant wrote when contesting, as text")
    preliminary_needed: bool = Field(
        description="The officer has to give a view first. Until then nothing below is filled in"
    )
    preliminary: Verdict | None = Field(description="The view of this officer")
    probability: float | None
    assessment: StaffExplanation | None = Field(
        description="Also missing when the details are no longer kept"
    )
    results: list[ReviewResult] = Field(description="What people have decided so far")
    opened: str = Field(description="Send it back with a view or a decision, to measure the time")


class PreliminaryView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: Verdict
    opened: str = Field(max_length=1_000)


class ReviewDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: Verdict
    category: Category
    rationale: Annotated[Rationale, Field(repr=False)]
    opened: str = Field(max_length=1_000)


class CaseDecidedProblem(Problem):
    result: ReviewResult | None = Field(
        default=None, description="With `case_decided`: what a colleague has decided"
    )


_ANSWERS: dict[int | str, dict[str, object]] = {
    401: {"model": Problem, "description": "The token is missing, wrong or expired"},
    403: {"model": Problem, "description": "Only an officer may do this"},
    422: {"model": Problem, "description": "Fields are missing or wrong"},
    503: {"model": Problem, "description": "The database is unavailable; nothing was stored"},
}
_CASE_ANSWERS = _ANSWERS | {
    404: {"model": Problem, "description": "No person has to look at such a case"}
}
_ACTION_ANSWERS = _CASE_ANSWERS | {
    409: {
        "model": CaseDecidedProblem,
        "description": "The case does not wait for this officer",
    }
}


@router.get("", summary="See the cases that wait for a person", responses=_ANSWERS)
def list_reviews(
    officer: CurrentStaff,
    service: CurrentService,
    response: Response,
    lane: Annotated[Lane | None, Query(description="Only cases of this lane")] = None,
    stage: Annotated[Stage | None, Query(description="Only first or contested cases")] = None,
    flag: Annotated[ScoreFlag | None, Query(description="Only cases with this flag")] = None,
) -> list[WaitingCase]:
    """Return them by age, the oldest first. The order never depends on the risk.

    A contested case is missing for the officer who declined it.
    """
    response.headers["Cache-Control"] = "no-store"
    with Session(service.engine) as session:
        waiting = list_waiting(session)
    cases = [
        WaitingCase(
            decision_id=decision.id,
            reference=decision.reference,
            stage=stage_of(decision, []),
            lane=decision.lane,
            flags=sorted(decision.score.flags),
            waiting_since=contest.created_at if contest else decision.created_at,
        )
        for decision, contest in waiting
        if contest is None or contest.first_officer != officer.name
    ]
    chosen = [
        case
        for case in cases
        if lane in (None, case.lane)
        and stage in (None, case.stage)
        and (flag is None or flag in case.flags)
    ]
    return sorted(chosen, key=lambda case: (case.waiting_since, case.reference))


@router.get("/{decision_id}", summary="Open a case", responses=_CASE_ANSWERS)
def open_review(
    decision_id: UUID,
    officer: CurrentStaff,
    service: CurrentService,
    response: Response,
    lang: Annotated[Language, Query(description="Language of the reasons")] = Language.ENGLISH,
) -> CaseView:
    """Show the facts. The score of a borderline case follows after the view of the officer."""
    response.headers["Cache-Control"] = "no-store"
    decision, actions = _find(service, decision_id, officer.name)
    return _view(service, decision, actions, officer.name, lang)


@router.post(
    "/{decision_id}/preliminary",
    status_code=HTTPStatus.CREATED,
    summary="Say what you think before you see the score",
    responses=_ACTION_ANSWERS,
)
def record_preliminary(
    decision_id: UUID,
    view: PreliminaryView,
    officer: CurrentStaff,
    service: CurrentService,
    response: Response,
    lang: Annotated[Language, Query(description="Language of the reasons")] = Language.ENGLISH,
) -> CaseView:
    """Keep a first view of a borderline case. It cannot be changed afterwards."""
    response.headers["Cache-Control"] = "no-store"
    decision, actions = _find(service, decision_id, officer.name)
    _require_waiting(decision, actions)
    if decision.lane is not Lane.BORDERLINE:
        detail = "Only a borderline case asks for a view first."
        raise ProblemError(HTTPStatus.CONFLICT, "preliminary_not_needed", detail)
    now = datetime.now(UTC)
    action = ReviewAction(
        decision_id=decision.id,
        stage=stage_of(decision, actions),
        kind=ActionKind.PRELIMINARY,
        officer=officer.name,
        verdict=view.verdict,
        seconds=_seconds_since(service.audit_key, view.opened, decision.id, officer.name, now),
        created_at=now,
    )
    try:
        with Session(service.engine) as session, session.begin():
            _record(session, service.audit_key, action)
    except IntegrityError:
        detail = "You have given your view already. It cannot be changed."
        raise ProblemError(HTTPStatus.CONFLICT, "preliminary_recorded", detail) from None
    return _view(service, decision, [*actions, action], officer.name, lang)


@router.post("/{decision_id}/decision", summary="Decide a case", responses=_ACTION_ANSWERS)
def decide_review(
    decision_id: UUID,
    made: ReviewDecision,
    officer: CurrentStaff,
    service: CurrentService,
    response: Response,
) -> ReviewResult:
    """Approve or decline, with a category and a reason in the officer's own words."""
    response.headers["Cache-Control"] = "no-store"
    decision, actions = _find(service, decision_id, officer.name)
    _require_waiting(decision, actions)
    if must_give_view(decision, actions, officer.name):
        raise view_needed()
    now = datetime.now(UTC)
    action = ReviewAction(
        decision_id=decision.id,
        stage=stage_of(decision, actions),
        kind=ActionKind.DECISION,
        officer=officer.name,
        verdict=made.verdict,
        category=made.category,
        rationale=made.rationale,
        seconds=_seconds_since(service.audit_key, made.opened, decision.id, officer.name, now),
        created_at=now,
    )
    step = _STEPS[action.stage, action.verdict]
    try:
        with Session(service.engine) as session, session.begin():
            # A write comes first, so that simultaneous decisions wait for each other.
            if action.stage is Stage.CONTEST:
                _close_contest(session, action)
            take_step(session, service.audit_key, decision, step, by=officer.name, now=now)
            _record(session, service.audit_key, action)
            warn_if_needed(session, service.audit_key, officer.name, now)
    except CaseMovedError:
        decision, actions = _find(service, decision_id, officer.name)
        _require_waiting(decision, actions)
        raise
    return _result(action)


def _find(service: Service, decision_id: UUID, officer: str) -> tuple[Decision, list[ReviewAction]]:
    """Read a case that a person has or had to look at."""
    with Session(service.engine) as session:
        decision = get_decision_by_id(session, decision_id)
        actions = get_review_actions(session, decision_id)
    if decision is None or decision.lane is Lane.AUTO_APPROVE:
        detail = "There is no case with this id that needs a person."
        raise ProblemError(HTTPStatus.NOT_FOUND, "case_not_found", detail)
    if decision.state is CaseState.CONTESTED and decision.reviewer_id == officer:
        detail = "You made the first decision, so somebody else has to look at this case now."
        raise ProblemError(HTTPStatus.CONFLICT, "second_officer_needed", detail)
    return decision, actions


def _require_waiting(decision: Decision, actions: Sequence[ReviewAction]) -> None:
    """Refuse a case that is decided, and say what was decided."""
    if is_waiting(decision):
        return
    results = _results(actions)
    raise ProblemError(
        HTTPStatus.CONFLICT,
        "case_decided",
        "A colleague has decided this case.",
        extra={"result": results[-1].model_dump(mode="json") if results else None},
    )


def _view(
    service: Service,
    decision: Decision,
    actions: Sequence[ReviewAction],
    officer: str,
    language: Language,
) -> CaseView:
    with Session(service.engine) as session:
        application = get_application(session, decision.reference)
        history = get_account_history(session, decision.reference)
        contest = get_contest(session, decision.id)
    hidden = must_give_view(decision, actions, officer)
    return CaseView(
        decision_id=decision.id,
        reference=decision.reference,
        stage=stage_of(decision, actions),
        state=decision.state,
        lane=decision.lane,
        flags=sorted(decision.score.flags),
        waiting_since=contest.created_at if contest else decision.created_at,
        application=application,
        history=history,
        statement=contest.statement if contest else None,
        preliminary_needed=hidden,
        preliminary=own_view(decision, actions, officer),
        probability=None if hidden else decision.score.probability,
        assessment=None if hidden else explain_to_staff(service, decision, language),
        results=[] if hidden else _results(actions),
        opened=_opened(service.audit_key, decision.id, officer),
    )


def _results(actions: Sequence[ReviewAction]) -> list[ReviewResult]:
    return [_result(action) for action in actions if action.kind is ActionKind.DECISION]


def _result(action: ReviewAction) -> ReviewResult:
    return ReviewResult.model_validate(
        {
            "stage": action.stage,
            "verdict": action.verdict,
            "decided_by": action.officer,
            "decided_at": action.created_at,
            "category": action.category,
            "rationale": action.rationale,
        }
    )


def _close_contest(session: Session, action: ReviewAction) -> None:
    overturned = action.verdict is Verdict.APPROVE
    closed = close_contest(
        session,
        action.decision_id,
        officer=action.officer,
        state=ContestState.OVERTURNED if overturned else ContestState.UPHELD,
        now=action.created_at,
    )
    if not closed:
        raise CaseMovedError(action.decision_id)


def _record(session: Session, key: SecretStr, action: ReviewAction) -> None:
    add_review_action(session, action)
    append(
        SqlAuditLog(session),
        key,
        event_type=f"review_{action.kind}",
        payload={"action": action.model_dump(mode="json")},
        occurred_at=action.created_at,
        decision_id=action.decision_id,
    )


# How long the officer looked at the case. The service signs when it was opened, so that the time
# does not depend on what a browser says.


def _opened(key: SecretStr, decision_id: UUID, officer: str) -> str:
    claims = {"case": str(decision_id), "by": officer, "at": datetime.now(UTC).timestamp()}
    return jwt.encode(claims, _opened_key(key), algorithm="HS256")


def _seconds_since(
    key: SecretStr, opened: str, decision_id: UUID, officer: str, now: datetime
) -> float:
    try:
        claims = jwt.decode(opened, _opened_key(key), algorithms=["HS256"])
        if (claims["case"], claims["by"]) != (str(decision_id), officer):
            raise jwt.InvalidTokenError
    except jwt.InvalidTokenError:
        detail = "Open the case first, and send back what came with it."
        problem = FieldProblem(field="opened", code="case_not_opened", detail=detail)
        raise invalid_request([problem]) from None
    return max(0.0, now.timestamp() - float(claims["at"]))


def _opened_key(key: SecretStr) -> bytes:
    return signing_key(key, purpose=b"case-opened-key")
