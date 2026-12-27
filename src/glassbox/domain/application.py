"""What an applicant submits."""

from enum import StrEnum
from typing import Annotated

from pydantic import Field

from glassbox.domain.base import DomainModel

# The currency of the source data is not documented, so amounts carry no currency.
# Strict, because `true` would otherwise count as 1.
Amount = Annotated[float, Field(gt=0, strict=True)]


class ContractType(StrEnum):
    CASH = "cash"
    REVOLVING = "revolving"


class Application(DomainModel):
    """The financial facts an applicant states.

    Gender and age have no field here, and unknown fields are rejected, so neither can reach
    the model through an application. External scores are missing on purpose too: they come from
    outside sources, and an applicant must not be able to supply their own.

    Only what is true of any application is checked here. The ranges the model was validated on
    belong to the feature registry.
    """

    contract_type: ContractType
    requested_amount: Amount
    annuity: Amount = Field(description="Regular repayment, over the same period as the income")
    income: Amount
    goods_price: Amount | None = Field(
        default=None, description="Price of the goods being financed, if there are any"
    )
    years_employed: float | None = Field(
        default=None,
        ge=0,
        strict=True,
        description="Years in the current job; empty without employment",
    )
