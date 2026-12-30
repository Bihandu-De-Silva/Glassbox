"""What a card customer submits."""

from typing import Annotated

from pydantic import Field

from glassbox.domain.base import DomainModel

# Every amount is compared with another one of the same application, so amounts carry no currency.
# Strict, because `true` would otherwise count as 1. The largest value only keeps sums finite.
LARGEST = 1e12
Limit = Annotated[float, Field(gt=0, le=LARGEST, strict=True)]
Bill = Annotated[float, Field(ge=-LARGEST, le=LARGEST, strict=True)]
Payment = Annotated[float, Field(ge=0, le=LARGEST, strict=True)]
MonthsLate = Annotated[float, Field(ge=0, le=9, multiple_of=1, strict=True)]


class Application(DomainModel):
    """An existing card customer asks for a credit limit, and states how the account was used.

    Gender and age have no field here, and unknown fields are rejected, so neither can reach
    the model through an application. Nothing is optional: a missing fact would be scored as if
    it were harmless. Somebody without a bill or a payment in a month states 0.

    Only what is true of any application is checked here. The ranges the model was validated on
    belong to the feature registry.
    """

    requested_limit: Limit = Field(description="Credit limit asked for")
    current_limit: Limit = Field(description="Credit limit of the card today")
    latest_bill: Bill = Field(description="Latest monthly bill; negative for a credit balance")
    previous_bill: Bill = Field(description="Bill of one month earlier")
    earlier_bill: Bill = Field(description="Bill of two months earlier")
    latest_payment: Payment = Field(description="Paid in the month of the latest bill")
    previous_payment: Payment = Field(description="Paid in the month before that")
    months_late: MonthsLate = Field(description="Whole months behind today; 9 means 9 or more")
    months_late_before: MonthsLate = Field(description="The same, one month earlier")
