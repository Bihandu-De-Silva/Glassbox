"""Let auditors see how a decision came about, compute it again and check the audit log."""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from glassbox.api.explanations import StaffExplanation, explain_to_staff
from glassbox.api.permissions import CurrentStaff
from glassbox.api.problems import Problem, ProblemError
from glassbox.api.replay import Replay, replay
from glassbox.api.service import CurrentService
from glassbox.audit import verify
from glassbox.config import Language
from glassbox.domain import (
    AccountHistory,
    Application,
    CaseState,
    Contest,
    Lane,
    ReviewAction,
    ScoreFlag,
)
from glassbox.store import (
    SqlAuditLog,
    get_account_history,
    get_application,
    get_contest,
    get_decision_by_id,
    get_review_actions,
    list_decisions,
)

router = APIRouter(prefix="/v1/audit")
SHOWN = 50


class DecisionLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision_id: UUID
    reference: str
    lane: Lane
    state: CaseState
    created_at: datetime


class EventLine(BaseModel):
    """One entry of the audit log. The log holds only a keyed hash of the content."""

    model_config = ConfigDict(extra="forbid")

    sequence: int
    type: str
    occurred_at: datetime


class DecisionRecord(BaseModel):
    """Everything that is kept about one decision."""

    model_config = ConfigDict(extra="forbid")

    decision_id: UUID
    reference: str
    created_at: datetime
    state: CaseState
    lane: Lane
    probability: float
    flags: list[ScoreFlag]
    bundle_id: str
    policy_version: str
    application: Application | None = Field(description="Missing once it has been erased")
    history: AccountHistory | None
    explanation: StaffExplanation | None
    actions: list[ReviewAction] = Field(description="What people thought and decided, in order")
    contest: Contest | None
    events: list[EventLine] = Field(description="Its entries in the audit log, in order")


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sequence: int
    reason: str


class ChainCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passed: bool
    checked: int = Field(description="How many entries are in order")
    last_hash: str | None = Field(description="Compare it with one that is stored elsewhere")
    broken: Entry | None = Field(description="The first entry that is not in order")


_ANSWERS: dict[int | str, dict[str, object]] = {
    401: {"model": Problem, "description": "The token is missing, wrong or expired"},
    403: {"model": Problem, "description": "Only an auditor may do this"},
    503: {"model": Problem, "description": "The database is unavailable"},
}
_ONE = _ANSWERS | {404: {"model": Problem, "description": "There is no such decision"}}


@router.get("/decisions", summary="Find a decision", responses=_ANSWERS)
def list_records(
    service: CurrentService,
    response: Response,
    reference: Annotated[str | None, Query(max_length=64, examples=["GBX-7K2M-9QPD"])] = None,
) -> list[DecisionLine]:
    """Return the one with this reference, or the latest 50."""
    response.headers["Cache-Control"] = "no-store"
    with Session(service.engine) as session:
        found = list_decisions(session, reference=reference, limit=SHOWN)
    return [
        DecisionLine(
            decision_id=decision.id,
            reference=decision.reference,
            lane=decision.lane,
            state=decision.state,
            created_at=decision.created_at,
        )
        for decision in found
    ]


@router.get("/decisions/{decision_id}", summary="See how a decision came about", responses=_ONE)
def show_record(
    decision_id: UUID,
    service: CurrentService,
    response: Response,
    lang: Annotated[Language, Query(description="Language of the reasons")] = Language.ENGLISH,
) -> DecisionRecord:
    """Return the inputs, the model and the policy, the score, the reasons and what people did."""
    response.headers["Cache-Control"] = "no-store"
    with Session(service.engine) as session:
        decision = get_decision_by_id(session, decision_id)
        if decision is None:
            raise _no_such_decision()
        application = get_application(session, decision.reference)
        history = get_account_history(session, decision.reference)
        actions = get_review_actions(session, decision_id)
        contest = get_contest(session, decision_id)
        events = SqlAuditLog(session).events_of(decision_id)
    return DecisionRecord(
        decision_id=decision.id,
        reference=decision.reference,
        created_at=decision.created_at,
        state=decision.state,
        lane=decision.lane,
        probability=decision.score.probability,
        flags=sorted(decision.score.flags),
        bundle_id=decision.score.bundle_id,
        policy_version=decision.policy_version,
        application=application,
        history=history,
        explanation=explain_to_staff(service, decision, lang),
        actions=actions,
        contest=contest,
        events=[
            EventLine(sequence=event.sequence, type=event.type, occurred_at=event.occurred_at)
            for event in events
        ],
    )


@router.post("/decisions/{decision_id}/replay", summary="Compute it again", responses=_ONE)
def replay_decision(
    decision_id: UUID, auditor: CurrentStaff, service: CurrentService, response: Response
) -> Replay:
    """Use the model and the policy of then, and compare. The replay itself is recorded."""
    response.headers["Cache-Control"] = "no-store"
    result = replay(
        service.engine, service.audit_key, service.bundles, decision_id, by=auditor.name
    )
    if result is None:
        raise _no_such_decision()
    return result


@router.get("/verify", summary="Check the audit log", responses=_ANSWERS)
def verify_log(service: CurrentService, response: Response) -> ChainCheck:
    """Follow the whole chain, and name the first entry that is not in order."""
    response.headers["Cache-Control"] = "no-store"
    with Session(service.engine) as session:
        result = verify(SqlAuditLog(session), service.audit_key)
    broken = result.broken
    return ChainCheck(
        passed=broken is None,
        checked=result.last.sequence if result.last else 0,
        last_hash=result.last.hash if result.last else None,
        broken=Entry(sequence=broken.sequence, reason=broken.reason) if broken else None,
    )


def _no_such_decision() -> ProblemError:
    detail = "There is no decision with this id."
    return ProblemError(HTTPStatus.NOT_FOUND, "decision_not_found", detail)
