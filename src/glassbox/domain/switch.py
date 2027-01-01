"""The emergency stop: whether an application may be approved without a person."""

from typing import Annotated

from pydantic import AwareDatetime, StringConstraints

from glassbox.domain.base import DomainModel
from glassbox.domain.decision import Identifier

SwitchReason = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=10, max_length=500)
]


class Switch(DomainModel):
    """One use of the emergency stop. The latest one counts."""

    paused: bool
    reason: SwitchReason
    changed_by: Identifier
    changed_at: AwareDatetime
