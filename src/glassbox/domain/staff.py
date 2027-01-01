"""The people who work with cases, and what kind of work they do."""

from enum import StrEnum
from typing import Annotated

from pydantic import Field

from glassbox.domain.base import DomainModel

# One spelling for each person, because the name says in the records who has decided.
Username = Annotated[str, Field(pattern=r"^[a-z][a-z0-9._-]{2,31}$", examples=["jonas.weber"])]


class Role(StrEnum):
    """Who holds a token. `glassbox.api.permissions` says what each may do."""

    APPLICANT = "applicant"
    OFFICER = "officer"  # Reviews cases and decides them
    AUDITOR = "auditor"  # Reads everything and changes nothing
    ADMIN = "admin"  # Manages staff accounts and sees no case


STAFF_ROLES = (Role.OFFICER, Role.AUDITOR, Role.ADMIN)


class StaffAccount(DomainModel):
    username: Username
    role: Role
    password_hash: str = Field(repr=False)
    disabled: bool = False
    demo: bool = Field(default=False, description="Works only while the service runs as a demo")
    # Counts up with each new password, so that tokens from before it stop working.
    token_version: int = Field(default=1, ge=1)
