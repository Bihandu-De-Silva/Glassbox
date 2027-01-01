"""Accept an application, decide, record both with the audit event, and show the status."""

from datetime import UTC, datetime
from enum import StrEnum
from http import HTTPStatus
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, Response
from pydantic import UUID4, BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from glassbox.api.access import (
    access_code,
    hash_access_code,
    hash_idempotency_key,
    new_reference,
)
from glassbox.api.auth import CurrentApplicant, no_such_application
from glassbox.api.problems import FieldProblem, Problem, ProblemError, invalid_request
from glassbox.api.service import CurrentService, Service
from glassbox.audit import append
from glassbox.domain import AccountHistory, Application, CaseState, Decision, Lane, Score
from glassbox.features import build_features, find_out_of_range, to_raw_columns
from glassbox.modeling.reference import flag_unusual
from glassbox.policy import decide, flag_request
from glassbox.store import (
    SqlAuditLog,
    add_application,
    add_decision,
    get_decision,
    get_submission,
)

router = APIRouter(prefix="/v1")

ATTEMPTS = 3


class SubmissionStatus(StrEnum):
    """What an applicant learns at once. There is no "declined": only a person can do that."""

    APPROVED = "approved"
    IN_REVIEW = "in_review"


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reference: str = Field(examples=["GBX-7K2M-9QPD"])
    access_code: str = Field(description="Opens this application. The service stores only its hash")
    status: SubmissionStatus


class PublicStatus(StrEnum):
    """What an applicant sees. "Not approved" always means that a person has decided."""

    APPROVED = "approved"
    IN_REVIEW = "in_review"
    NOT_APPROVED = "not_approved"


class ApplicationView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reference: str
    status: PublicStatus


@router.post(
    "/applications",
    status_code=HTTPStatus.CREATED,
    summary="Submit an application",
    responses={
        409: {"model": Problem, "description": "The key was used with another application"},
        422: {"model": Problem, "description": "Fields are missing, wrong or out of range"},
        503: {"model": Problem, "description": "The database is unavailable; nothing was decided"},
    },
)
def submit_application(
    application: Application,
    idempotency_key: Annotated[
        UUID4,
        Header(
            alias="Idempotency-Key",
            description="A new random UUID (version 4) for each application. Sending the same "
            "request again returns the first result. Keep it as secret as the access code.",
        ),
    ],
    service: CurrentService,
    response: Response,
) -> Submission:
    """Record an application and say whether it is approved or being reviewed by a person."""
    response.headers["Cache-Control"] = "no-store"  # The answer contains the access code.
    key_hash = hash_idempotency_key(idempotency_key)

    if earlier := _earlier_result(service, key_hash, application, idempotency_key):
        return earlier
    history = _look_up(service, application)
    score = _score(service, application, history)
    for attempt in range(1, ATTEMPTS + 1):
        try:
            decision = _record(service, application, history, score, idempotency_key, key_hash)
        except IntegrityError:
            # The same request arrived twice at once and the other one was first, or, very rarely,
            # the new reference is taken.
            if earlier := _earlier_result(service, key_hash, application, idempotency_key):
                return earlier
            if attempt == ATTEMPTS:
                raise
        else:
            return _submission(service, decision, idempotency_key)
    raise AssertionError("the loop returns or raises")


@router.get(
    "/applications/{reference}",
    summary="See the status of your application",
    responses={
        401: {"model": Problem, "description": "The token is missing, wrong or expired"},
        404: {"model": Problem, "description": "The token does not open such an application"},
        503: {"model": Problem, "description": "The database is unavailable"},
    },
)
def show_application(
    reference: str, applicant: CurrentApplicant, service: CurrentService, response: Response
) -> ApplicationView:
    """Say whether the application is approved, being reviewed by a person, or not approved."""
    response.headers["Cache-Control"] = "no-store"
    applicant.require(reference)
    with Session(service.engine) as session:
        decision = get_decision(session, reference)
    if decision is None:
        raise no_such_application()
    return ApplicationView(reference=reference, status=_public_status(decision.state))


def _public_status(state: CaseState) -> PublicStatus:
    # Every state is listed, so that mypy reports a new one that is missing here.
    match state:
        case CaseState.FINAL_APPROVED:
            return PublicStatus.APPROVED
        case CaseState.SCORED | CaseState.IN_REVIEW | CaseState.CONTESTED:
            return PublicStatus.IN_REVIEW
        case CaseState.FINAL_DECLINED | CaseState.FINAL_UPHELD:
            return PublicStatus.NOT_APPROVED


def _earlier_result(
    service: Service, key_hash: str, application: Application, idempotency_key: UUID
) -> Submission | None:
    # In a transaction of its own. SQLite can refuse one that reads first and writes later.
    with Session(service.engine) as session:
        found = get_submission(session, key_hash)
    if found is None:
        return None
    submitted, decision = found
    if submitted != application:
        raise ProblemError(
            HTTPStatus.CONFLICT,
            "idempotency_key_reused",
            "This Idempotency-Key was used with another application. Use a new one.",
        )
    return _submission(service, decision, idempotency_key)


def _look_up(service: Service, application: Application) -> AccountHistory:
    """Find the history of the account, as a bank would in its own systems."""
    history = service.accounts.get(application.account_id)
    if history is None:
        detail = "There is no account with this number."
        raise invalid_request(
            [FieldProblem(field="account_id", code="unknown_account", detail=detail)]
        )
    return history


def _score(service: Service, application: Application, history: AccountHistory) -> Score:
    """Check the ranges and compute the score. The caller has stored nothing yet."""
    model = service.bundle.model
    raw = to_raw_columns([history])
    if problems := find_out_of_range(raw, model.registry):
        raise invalid_request(
            [
                FieldProblem(
                    field="account_id",
                    code="out_of_range",
                    detail=f"The history of this account cannot be scored: {problem.feature} "
                    f"must be from {problem.lowest:g} to {problem.highest:g}",
                )
                for problem in problems
            ]
        )
    # Before extreme values are cut, because afterwards nothing would be unusual any more
    [unusual] = flag_unusual(build_features(raw, model.registry), service.bundle.reference)
    return Score(
        probability=float(model.score(raw)[0]),
        bundle_id=service.bundle.manifest.bundle_id,
        flags=unusual | flag_request(application, history.current_limit, service.bundle.policy),
    )


def _record(
    service: Service,
    application: Application,
    history: AccountHistory,
    score: Score,
    idempotency_key: UUID,
    key_hash: str,
) -> Decision:
    """Write the decision, the application and the audit event, or none of them."""
    policy = service.bundle.policy
    lane = decide(score.probability, score.flags, policy)
    decision = Decision(
        id=uuid4(),
        reference=new_reference(),
        score=score,
        lane=lane,
        state=CaseState.FINAL_APPROVED if lane is Lane.AUTO_APPROVE else CaseState.IN_REVIEW,
        policy_version=policy.version,
        created_at=datetime.now(UTC),
    )
    # Hashing is slow on purpose, so it comes before the transaction that others wait for.
    code_hash = hash_access_code(
        access_code(service.audit_key, idempotency_key, decision.reference)
    )
    with Session(service.engine) as session, session.begin():
        # The first statement is a write, so simultaneous requests wait for each other here.
        add_decision(session, decision)
        add_application(
            session,
            decision.reference,
            application,
            history,
            access_code_hash=code_hash,
            idempotency_key_hash=key_hash,
            created_at=decision.created_at,
        )
        append(
            SqlAuditLog(session),
            service.audit_key,
            event_type="decision_recorded",
            payload={
                "application": application.model_dump(mode="json"),
                "account_history": history.model_dump(mode="json"),
                "decision": decision.model_dump(mode="json"),
            },
            occurred_at=decision.created_at,
            decision_id=decision.id,
        )
    return decision


def _submission(service: Service, decision: Decision, idempotency_key: UUID) -> Submission:
    """Build the answer from what never changes, so that a repeated request gets the same one."""
    approved = decision.lane is Lane.AUTO_APPROVE  # The state moves on when a person decides.
    return Submission(
        reference=decision.reference,
        access_code=access_code(service.audit_key, idempotency_key, decision.reference),
        status=SubmissionStatus.APPROVED if approved else SubmissionStatus.IN_REVIEW,
    )
