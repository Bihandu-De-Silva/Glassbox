"""Explain a decision: plain sentences for the applicant, all details for the staff."""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from enum import StrEnum
from http import HTTPStatus
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from glassbox.api.cases import must_give_view, view_needed
from glassbox.api.permissions import Applicant, CurrentReader, Staff
from glassbox.api.problems import Problem, ProblemError
from glassbox.api.service import CurrentService, Service
from glassbox.api.status import PublicStatus, public_status
from glassbox.audit import append
from glassbox.config import Language
from glassbox.domain import (
    AccountHistory,
    ActionKind,
    CaseState,
    Category,
    Counterfactual,
    Decision,
    Explanation,
    Lane,
    Outcome,
    ReasonCode,
    ReviewAction,
    Role,
    ScoreFlag,
)
from glassbox.explain import explain_case
from glassbox.features import to_raw_columns
from glassbox.store import (
    SqlAuditLog,
    add_explanation,
    get_account_history,
    get_decision_by_id,
    get_explanation,
    get_review_actions,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1")


class DecidedBy(StrEnum):
    SYSTEM = "system"
    PERSON = "person"


class ReasonView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: ReasonCode
    text: str


class AlternativeView(BaseModel):
    """Changes that would have led to approval. Amounts are plain numbers without a currency."""

    model_config = ConfigDict(extra="forbid")

    changes: Counterfactual
    note: Literal["other_details_unchanged"] = "other_details_unchanged"


class ApplicantExplanation(BaseModel):
    """What an applicant sees. A test makes sure that nothing internal gets in here."""

    model_config = ConfigDict(extra="forbid")

    reference: str
    status: PublicStatus
    decided_by: DecidedBy
    reasons: list[ReasonView] = Field(description="Empty after an approval")
    alternatives: list[AlternativeView]
    search: Outcome = Field(description="What became of the search for alternatives")
    decided_because: Category | None = Field(
        description="What the person who decided named as the main point. Missing after an approval"
    )
    can_contest: bool


class ContributionView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feature: str
    log_odds: float = Field(description="Above zero, it raised the estimated risk")


class StaffExplanation(BaseModel):
    """What the staff sees."""

    model_config = ConfigDict(extra="forbid")

    reference: str
    state: CaseState
    lane: Lane
    probability: float
    flags: list[ScoreFlag]
    bundle_id: str
    policy_version: str
    reasons: list[ReasonView]
    alternatives: list[AlternativeView]
    search: Outcome
    base: float = Field(description="Log-odds before any feature counts")
    contributions: list[ContributionView] = Field(description="Largest effect first")
    latest_status_decides: bool = Field(
        description="The latest repayment status alone supplies most of what raised the risk"
    )


@router.get(
    "/decisions/{decision_id}/explanation",
    summary="See why a decision came out as it did",
    response_model_exclude_none=True,
    responses={
        401: {"model": Problem, "description": "The token is missing, wrong or expired"},
        403: {"model": Problem, "description": "The token is for another kind of work"},
        404: {"model": Problem, "description": "The token does not open such a decision"},
        409: {
            "model": Problem,
            "description": "A person has to decide or give a view first",
        },
        422: {"model": Problem, "description": "The id or the language is not a valid one"},
        503: {"model": Problem, "description": "The database is unavailable"},
    },
)
def show_explanation(
    decision_id: UUID,
    reader: CurrentReader,
    service: CurrentService,
    response: Response,
    lang: Annotated[Language, Query(description="Language of the reasons")] = Language.ENGLISH,
) -> ApplicantExplanation | StaffExplanation:
    """Give the reasons, and what would have led to approval.

    An applicant gets them as soon as the decision is final, and the staff at any time.
    """
    response.headers["Cache-Control"] = "no-store"
    with Session(service.engine) as session:
        decision = get_decision_by_id(session, decision_id)
    applicant = reader if isinstance(reader, Applicant) else None
    if decision is None or (applicant and not applicant.opens(decision.reference)):
        detail = "There is no decision with this id that you can open."
        raise ProblemError(HTTPStatus.NOT_FOUND, "decision_not_found", detail)
    if applicant and public_status(decision.state) is PublicStatus.IN_REVIEW:
        detail = "A person is looking at this application. The reasons follow with the decision."
        raise ProblemError(HTTPStatus.CONFLICT, "decision_not_final", detail)
    with Session(service.engine) as session:
        actions = get_review_actions(session, decision.id)
    if isinstance(reader, Staff) and reader.role is Role.OFFICER:
        if must_give_view(decision, actions, reader.name):
            raise view_needed()
    explanation = _find(service, decision)
    if explanation is None:
        detail = "The details of this decision are no longer kept."
        raise ProblemError(HTTPStatus.NOT_FOUND, "explanation_not_kept", detail)
    if applicant:
        return _for_applicant(service, decision, explanation, actions, lang)
    return _for_staff(service, decision, explanation, lang)


def explain_to_staff(
    service: Service, decision: Decision, language: Language
) -> StaffExplanation | None:
    """Return all details, or None when they are no longer kept."""
    explanation = _find(service, decision)
    return _for_staff(service, decision, explanation, language) if explanation else None


def record_explanation(service: Service, decision: Decision, history: AccountHistory) -> None:
    """Explain a new decision. It is stored already, so nothing that fails here can change it.

    What is missing afterwards is made up for when somebody asks.
    """
    try:
        _create(service, decision, history)
    except Exception as error:
        logger.error("a decision could not be explained yet: %s", type(error).__name__)


def _find(service: Service, decision: Decision) -> Explanation | None:
    """Read the explanation, or create the one that is missing."""
    with Session(service.engine) as session:
        found = get_explanation(session, decision.reference)
        history = get_account_history(session, decision.reference)
    if found is not None:
        return found
    # Another bundle would explain a decision that it did not make.
    if history is None or decision.score.bundle_id != service.bundle.manifest.bundle_id:
        return None
    try:
        return _create(service, decision, history)
    except IntegrityError:  # Somebody else asked at the same time, or the case was just erased.
        with Session(service.engine) as session:
            return get_explanation(session, decision.reference)


def _create(service: Service, decision: Decision, history: AccountHistory) -> Explanation:
    raw = to_raw_columns([history])
    explanation = explain_case(raw, service.bundle, decision.score, decision.lane)
    now = datetime.now(UTC)
    with Session(service.engine) as session, session.begin():
        add_explanation(session, decision.reference, explanation, created_at=now)
        append(
            SqlAuditLog(session),
            service.audit_key,
            event_type="explanation_recorded",
            payload={"explanation": explanation.model_dump(mode="json")},
            occurred_at=now,
            decision_id=decision.id,
        )
    return explanation


def _for_applicant(
    service: Service,
    decision: Decision,
    explanation: Explanation,
    actions: Sequence[ReviewAction],
    language: Language,
) -> ApplicantExplanation:
    status = public_status(decision.state)
    # An approval needs no reasons, also when a person gave it against the proposal.
    approved = status is PublicStatus.APPROVED
    decided = [action for action in actions if action.kind is ActionKind.DECISION]
    return ApplicantExplanation(
        reference=decision.reference,
        status=status,
        decided_by=DecidedBy.PERSON if decision.reviewer_id else DecidedBy.SYSTEM,
        reasons=[] if approved else _reasons(service, explanation, language),
        alternatives=[] if approved else _alternatives(explanation),
        search=Outcome.NOT_NEEDED if approved else explanation.outcome,
        decided_because=None if approved or not decided else decided[-1].category,
        can_contest=decision.state is CaseState.FINAL_DECLINED,
    )


def _for_staff(
    service: Service, decision: Decision, explanation: Explanation, language: Language
) -> StaffExplanation:
    by_size = sorted(
        explanation.contributions.by_feature.items(), key=lambda item: abs(item[1]), reverse=True
    )
    return StaffExplanation(
        reference=decision.reference,
        state=decision.state,
        lane=decision.lane,
        probability=decision.score.probability,
        flags=sorted(decision.score.flags),
        bundle_id=decision.score.bundle_id,
        policy_version=decision.policy_version,
        reasons=_reasons(service, explanation, language),
        alternatives=_alternatives(explanation),
        search=explanation.outcome,
        base=explanation.contributions.base,
        contributions=[ContributionView(feature=name, log_odds=value) for name, value in by_size],
        latest_status_decides=explanation.latest_status_decides,
    )


def _reasons(service: Service, explanation: Explanation, language: Language) -> list[ReasonView]:
    texts = service.reason_texts
    return [
        ReasonView(code=reason.code, text=texts.sentence(reason, language))
        for reason in explanation.reasons
    ]


def _alternatives(explanation: Explanation) -> list[AlternativeView]:
    return [AlternativeView(changes=change) for change in explanation.alternatives]
