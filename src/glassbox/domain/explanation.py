"""Why a decision came out as it did, and what would have changed it."""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import ConfigDict, Field, model_validator

from glassbox.domain.application import Amount
from glassbox.domain.base import DomainModel

Months = Annotated[int, Field(gt=0)]


class ReasonCode(StrEnum):
    """Reasons an applicant can be given. A person writes the text for each, in EN and DE."""

    AFFORDABILITY = "AFFORDABILITY"
    REPAYMENT_HISTORY = "REPAYMENT_HISTORY"
    EXTERNAL_SCORE = "EXTERNAL_SCORE"
    SHORT_HISTORY = "SHORT_HISTORY"


class _Change(DomainModel):
    model_config = ConfigDict(
        validate_by_name=True, validate_by_alias=True, serialize_by_alias=True
    )


class AmountReduction(_Change):
    """A smaller loan. Suggesting a larger one is not allowed."""

    from_: Amount = Field(alias="from")
    to: Amount

    @model_validator(mode="after")
    def _goes_down(self) -> Self:
        if self.to >= self.from_:
            raise ValueError("the requested amount may only go down")
        return self


class TermChange(_Change):
    """A shorter or longer repayment term, in whole months."""

    from_: Months = Field(alias="from")
    to: Months

    @model_validator(mode="after")
    def _differs(self) -> Self:
        if self.to == self.from_:
            raise ValueError("the term must change")
        return self


class Counterfactual(DomainModel):
    """Changes that would have led to automatic approval.

    Amount and term are the only things an applicant can act on, so they are the only fields.
    """

    requested_amount: AmountReduction | None = None
    term_months: TermChange | None = None

    @model_validator(mode="after")
    def _changes_something(self) -> Self:
        if self.requested_amount is None and self.term_months is None:
            raise ValueError("a counterfactual must change something")
        return self
