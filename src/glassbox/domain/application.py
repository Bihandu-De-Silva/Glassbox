"""What a card customer submits, and what the bank already knows about the account."""

from typing import Annotated

from pydantic import Field

from glassbox.domain.base import DomainModel

# Every amount is compared with another one of the same account, so amounts carry no currency.
# Strict, because `true` would otherwise count as 1. The largest value only keeps sums finite.
LARGEST = 1e12
MONTHS = 6
Limit = Annotated[float, Field(gt=0, le=LARGEST, strict=True)]
Bill = Annotated[float, Field(ge=-LARGEST, le=LARGEST, strict=True)]
Payment = Annotated[float, Field(ge=0, le=LARGEST, strict=True)]
MonthsLate = Annotated[float, Field(ge=0, le=9, multiple_of=1, strict=True)]
AccountId = Annotated[str, Field(pattern=r"^SAMPLE-[0-9]{2}$")]


class Application(DomainModel):
    """An existing card customer asks for a credit limit.

    Gender and age have no field here, and unknown fields are rejected, so neither can reach
    the model through an application. The history is not a field either: the service looks it up,
    so nobody can make their own account look better.
    """

    account_id: AccountId = Field(description="One of the invented accounts of this demo")
    requested_limit: Limit = Field(description="Credit limit asked for")


class Month(DomainModel):
    """One month of a card account."""

    bill: Bill = Field(description="Monthly bill; negative for a credit balance")
    payment: Payment = Field(description="Paid during the month, for the bill of the month before")
    months_late: MonthsLate = Field(description="Whole months behind; 9 means 9 or more")


class AccountHistory(DomainModel):
    """How an account was used. Nothing is optional: a missing fact would look harmless.

    Only what is true of any account is checked here. The ranges the model was validated on
    belong to the feature registry.
    """

    current_limit: Limit = Field(description="Credit limit of the card today")
    months: tuple[Month, ...] = Field(
        min_length=MONTHS, max_length=MONTHS, description="Six months, the latest one first"
    )
