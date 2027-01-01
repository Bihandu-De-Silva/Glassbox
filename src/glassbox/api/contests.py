"""Let applicants ask for a second look at a decline. They never have to say why."""

from datetime import UTC, datetime
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from glassbox.api.cases import CaseMovedError, take_step
from glassbox.api.permissions import CurrentApplicant
from glassbox.api.problems import Problem, ProblemError
from glassbox.api.service import CurrentService
from glassbox.audit import append
from glassbox.domain import CaseState, Contest, ContestState, Statement
from glassbox.policy import Action
from glassbox.store import SqlAuditLog, add_contest, get_contest, get_decision_by_id

router = APIRouter(prefix="/v1")


class ContestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    statement: Annotated[Statement, Field(repr=False, description="Optional; a person reads it")]


class ContestView(BaseModel):
    """What the applicant sees of the request."""

    model_config = ConfigDict(extra="forbid")

    state: ContestState
    made_at: datetime
    decided_at: datetime | None


@router.post(
    "/decisions/{decision_id}/contest",
    status_code=HTTPStatus.CREATED,
    summary="Ask another person to look at a decline",
    responses={
        401: {"model": Problem, "description": "The token is missing, wrong or expired"},
        403: {"model": Problem, "description": "Only the applicant may do this"},
        404: {"model": Problem, "description": "The token does not open such a decision"},
        409: {"model": Problem, "description": "It is not declined, or was contested before"},
        422: {"model": Problem, "description": "The statement is too long"},
        503: {"model": Problem, "description": "The database is unavailable; nothing was stored"},
    },
)
def contest_decision(
    decision_id: UUID,
    request: ContestRequest,
    applicant: CurrentApplicant,
    service: CurrentService,
    response: Response,
) -> ContestView:
    """Send the case back to the queue, for somebody who has not decided it before."""
    response.headers["Cache-Control"] = "no-store"
    with Session(service.engine) as session:
        decision = get_decision_by_id(session, decision_id)
        earlier = get_contest(session, decision_id)
    if decision is None or decision.reference != applicant.reference:
        detail = "There is no decision with this id that you can open."
        raise ProblemError(HTTPStatus.NOT_FOUND, "decision_not_found", detail)
    if earlier is not None:
        raise _already_contested()
    if decision.state is not CaseState.FINAL_DECLINED or decision.reviewer_id is None:
        detail = "Only a decision that was not in your favour can be looked at again."
        raise ProblemError(HTTPStatus.CONFLICT, "not_declined", detail)
    now = datetime.now(UTC)
    contest = Contest(
        decision_id=decision.id,
        statement=request.statement,
        first_officer=decision.reviewer_id,
        created_at=now,
    )
    try:
        with Session(service.engine) as session, session.begin():
            add_contest(session, contest)
            append(
                SqlAuditLog(session),
                service.audit_key,
                event_type="contest_recorded",
                payload={"contest": contest.model_dump(mode="json")},
                occurred_at=now,
                decision_id=decision.id,
            )
            take_step(session, service.audit_key, decision, Action.CONTEST, by="applicant", now=now)
    except (IntegrityError, CaseMovedError):
        raise _already_contested() from None
    return view_contest(contest)


def view_contest(contest: Contest) -> ContestView:
    return ContestView(
        state=contest.state, made_at=contest.created_at, decided_at=contest.decided_at
    )


def _already_contested() -> ProblemError:
    detail = "You have asked for a second look already. That is possible once."
    return ProblemError(HTTPStatus.CONFLICT, "already_contested", detail)
