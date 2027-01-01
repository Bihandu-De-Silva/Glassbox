"""What a person does with a case. Their view of it is kept apart from that of the model."""

from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import AwareDatetime, Field, StringConstraints, model_validator

from glassbox.domain.base import DomainModel
from glassbox.domain.decision import Lane
from glassbox.domain.staff import Username


class Verdict(StrEnum):
    APPROVE = "approve"
    DECLINE = "decline"


class Stage(StrEnum):
    """Which look at the case this is. The second one needs a different person."""

    FIRST = "first"
    CONTEST = "contest"


class ActionKind(StrEnum):
    PRELIMINARY = "preliminary"  # Before seeing the score
    DECISION = "decision"


class Category(StrEnum):
    """What decided the case for the officer. An applicant who is declined can read it."""

    REPAYMENT_HISTORY = "repayment_history"
    CREDIT_USE = "credit_use"
    PAYMENT_AMOUNT = "payment_amount"
    REQUESTED_LIMIT = "requested_limit"
    UNCLEAR_DATA = "unclear_data"
    OTHER_CIRCUMSTANCES = "other_circumstances"  # Something that the score does not consider


Rationale = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2_000)
]


class ReviewAction(DomainModel):
    """One entry about what an officer thought or decided. It is never changed."""

    decision_id: UUID
    stage: Stage
    kind: ActionKind
    officer: Username
    verdict: Verdict
    category: Category | None = None
    rationale: Rationale | None = Field(default=None, repr=False)
    seconds: float = Field(ge=0, description="Since the officer last opened the case")
    created_at: AwareDatetime

    @model_validator(mode="after")
    def _a_decision_is_justified(self) -> Self:
        justified = self.category is not None and self.rationale is not None
        if self.kind is ActionKind.DECISION and not justified:
            raise ValueError("a decision needs a category and a rationale")
        if self.kind is ActionKind.PRELIMINARY and (self.category or self.rationale):
            raise ValueError("a preliminary view is only a view")
        return self


class ContestState(StrEnum):
    WAITING = "waiting"
    OVERTURNED = "overturned"
    UPHELD = "upheld"


# Shown to a person as plain text, and never sent to a language model
Statement = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2_000)]


class Contest(DomainModel):
    """The request of an applicant that somebody else looks at a decline."""

    decision_id: UUID
    statement: Statement = Field(repr=False)
    state: ContestState = ContestState.WAITING
    first_officer: str
    second_officer: str | None = None
    created_at: AwareDatetime
    decided_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def _somebody_else_decides(self) -> Self:
        waiting = self.state is ContestState.WAITING
        if waiting != (self.second_officer is None) or waiting != (self.decided_at is None):
            raise ValueError("a contest is decided by a second officer")
        if self.second_officer == self.first_officer:
            raise ValueError("the first officer cannot decide the contest")
        return self


class ReviewedCase(DomainModel):
    """A decision of a person, with what is needed to judge how people decide."""

    decision_id: UUID
    lane: Lane
    officer: str
    verdict: Verdict
    preliminary: Verdict | None
    seconds: float
    decided_at: AwareDatetime


class ReviewFigures(DomainModel):
    """How people decided. A figure is missing when it would rest on too few cases."""

    cases: int
    proposals: int = Field(description="Cases in which the system had proposed a decline")
    override_rate: float | None = Field(description="Share of the proposals that were overruled")
    median_seconds: float | None = Field(description="From opening the case to the decision")
    first_views: int = Field(description="Cases with a view that was given before the score")
    agreement: float | None = Field(description="Share in which that view was also the decision")
