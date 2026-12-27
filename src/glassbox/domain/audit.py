"""One entry of the audit log."""

from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, Field

from glassbox.domain.base import DomainModel

HexHash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class AuditEvent(DomainModel):
    """What happened and when, chained to the event before it. `glassbox.audit` creates it."""

    sequence: int = Field(ge=1)
    type: str = Field(min_length=1, max_length=64)
    decision_id: UUID | None
    occurred_at: AwareDatetime
    payload_hmac: HexHash
    previous_hash: HexHash
    hash: HexHash
