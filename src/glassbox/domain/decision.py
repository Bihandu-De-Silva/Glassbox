"""The score, the lane it leads to, and the decision that is recorded."""

from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import AwareDatetime, Field, field_serializer, model_validator

from glassbox.domain.base import DomainModel

Identifier = Annotated[str, Field(min_length=1)]
Reference = Annotated[str, Field(pattern=r"^GBX-[0-9A-Z]{4}-[0-9A-Z]{4}$")]


class ScoreFlag(StrEnum):
    """Why a score needs a person to look at it, whatever its probability."""

    DATA_QUALITY = "data_quality"
    LARGE_RAISE = "large_raise"  # The request is far above the present limit.
    OUT_OF_DISTRIBUTION = "out_of_distribution"
    PAUSED = "paused"  # Somebody had stopped automatic approval. Says nothing about the case.


class Score(DomainModel):
    """The output of one model bundle for one application."""

    probability: float = Field(ge=0, le=1, description="Calibrated probability of default")
    bundle_id: Identifier
    flags: frozenset[ScoreFlag] = frozenset()

    @field_serializer("flags")
    def _in_stable_order(self, flags: frozenset[ScoreFlag]) -> list[ScoreFlag]:
        return sorted(flags)  # The audit log hashes this, so the order must not vary.


class Lane(StrEnum):
    """What the policy recommends. No lane declines: the system may only propose it."""

    AUTO_APPROVE = "auto_approve"
    BORDERLINE = "borderline"
    DECLINE_PROPOSED = "decline_proposed"


class CaseState(StrEnum):
    """Where a case stands. The allowed transitions belong to `glassbox.policy`."""

    SCORED = "scored"
    IN_REVIEW = "in_review"
    FINAL_APPROVED = "final_approved"
    FINAL_DECLINED = "final_declined"
    CONTESTED = "contested"
    FINAL_UPHELD = "final_upheld"


# States that only exist because a person declined the application
_DECLINED_BY_A_PERSON = {CaseState.FINAL_DECLINED, CaseState.CONTESTED, CaseState.FINAL_UPHELD}


class Decision(DomainModel):
    """The record of one decision. An instance that breaks an oversight rule cannot be built."""

    id: UUID
    reference: Reference
    score: Score
    lane: Lane
    state: CaseState
    policy_version: Identifier
    created_at: AwareDatetime
    reviewer_id: Identifier | None = None

    @model_validator(mode="after")
    def _flagged_score_goes_to_a_person(self) -> Self:
        if self.lane is Lane.AUTO_APPROVE and self.score.flags:
            raise ValueError("a flagged score cannot be approved automatically")
        return self

    @model_validator(mode="after")
    def _person_decides(self) -> Self:
        if self.reviewer_id is not None:
            return self
        if self.state in _DECLINED_BY_A_PERSON:
            raise ValueError(f"state {self.state} requires a reviewer")
        if self.state is CaseState.FINAL_APPROVED and self.lane is not Lane.AUTO_APPROVE:
            raise ValueError(f"approving a case in lane {self.lane} requires a reviewer")
        return self
