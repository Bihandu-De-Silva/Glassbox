"""Show the invented accounts that an application can name."""

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from glassbox.api.service import CurrentService
from glassbox.domain import AccountHistory

router = APIRouter(prefix="/v1")


class SampleAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: str = Field(examples=["SAMPLE-01"])
    history: AccountHistory


@router.get("/sample-accounts", summary="See the invented accounts of this demo")
def list_sample_accounts(service: CurrentService) -> list[SampleAccount]:
    """Return each account with its six months. Nobody behind them exists.

    A bank would look up the account of the person who is signed in, and this list would not exist.
    """
    return [
        SampleAccount(account_id=account_id, history=history)
        for account_id, history in service.accounts.items()
    ]
