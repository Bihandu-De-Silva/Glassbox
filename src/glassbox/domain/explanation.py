"""Why a decision came out as it did, and what would have changed it."""

from collections.abc import Mapping
from enum import StrEnum
from typing import Self

from pydantic import ConfigDict, Field, model_validator

from glassbox.domain.application import MonthsLate, Payment
from glassbox.domain.base import DomainModel


class ReasonCode(StrEnum):
    """Reasons an applicant can be given. A person writes the text for each, in EN and DE."""

    REPAYMENT_HISTORY = "REPAYMENT_HISTORY"
    CREDIT_USE = "CREDIT_USE"
    PAYMENT_AMOUNT = "PAYMENT_AMOUNT"


class Reason(DomainModel):
    """One reason. `specific` says that the sentence stating a fact holds for this account."""

    code: ReasonCode
    specific: bool


class Contributions(DomainModel):
    """How far each feature moved one raw score away from the base value, in log-odds."""

    base: float
    by_feature: Mapping[str, float]

    @property
    def raw_score(self) -> float:
        return self.base + sum(self.by_feature.values())


class _Change(DomainModel):
    model_config = ConfigDict(
        validate_by_name=True, validate_by_alias=True, serialize_by_alias=True
    )


class PaymentIncrease(_Change):
    """A larger payment. Suggesting a smaller one is not allowed."""

    from_: Payment = Field(alias="from")
    to: Payment

    @model_validator(mode="after")
    def _goes_up(self) -> Self:
        if self.to <= self.from_:
            raise ValueError("the payment may only go up")
        return self


class DelayReduction(_Change):
    """Fewer months behind with the payments."""

    from_: MonthsLate = Field(alias="from")
    to: MonthsLate

    @model_validator(mode="after")
    def _goes_down(self) -> Self:
        if self.to >= self.from_:
            raise ValueError("the delay may only go down")
        return self


class Counterfactual(DomainModel):
    """Changes that would have led to automatic approval.

    Only recent repayment can change. The limits have no field here: in the data, a higher limit
    goes with fewer defaults, which does not show that asking for another one would help.
    """

    latest_payment: PaymentIncrease | None = None
    months_late: DelayReduction | None = None

    @model_validator(mode="after")
    def _changes_something(self) -> Self:
        if self.latest_payment is None and self.months_late is None:
            raise ValueError("a counterfactual must change something")
        return self


class Outcome(StrEnum):
    """What became of the search for alternatives."""

    FOUND = "found"
    NONE_FOUND = "none_found"  # No combination leads to approval.
    NONE_FOUND_IN_TIME = "none_found_in_time"  # Not every combination was tried.
    NOT_NEEDED = "not_needed"  # The system approved the application.
    UNAVAILABLE = "unavailable"  # The search failed. The decision does not depend on it.


class Explanation(DomainModel):
    """Everything that is kept about why a decision came out as it did."""

    contributions: Contributions
    reasons: tuple[Reason, ...] = Field(max_length=4)
    outcome: Outcome
    alternatives: tuple[Counterfactual, ...] = Field(default=(), max_length=3)
    latest_status_decides: bool = Field(description="One input supplies most of the upward push")

    @model_validator(mode="after")
    def _outcome_fits(self) -> Self:
        if (self.outcome is Outcome.FOUND) != bool(self.alternatives):
            raise ValueError("there are alternatives exactly when the search found some")
        return self
