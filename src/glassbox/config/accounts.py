"""The invented accounts of the demo, read from `sample_accounts.yaml`."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from glassbox.config.files import load_yaml
from glassbox.domain import AccountHistory
from glassbox.domain.application import AccountId


class SampleAccounts(BaseModel):
    """Stands in for the systems of a bank, which would know the history of a real account."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    accounts: dict[AccountId, AccountHistory] = Field(min_length=1)


def load_sample_accounts(path: Path) -> SampleAccounts:
    """Read and check the accounts."""
    return load_yaml(path, SampleAccounts)
