"""What the page remembers about an application that is being sent."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any
from uuid import uuid4

from glassbox.ui.client import NotSaved, Receipt, Refused, Unsure


@dataclass(frozen=True)
class Attempt:
    """One application and its key, from the first click until the service gives a clear answer.

    The key stays the same, so clicking twice or trying again cannot store it twice.
    """

    application: Mapping[str, Any]
    key: str
    sending: bool = True
    unsure: bool = False  # An earlier request may have been stored.

    def after(self, outcome: Receipt | Refused | NotSaved | Unsure) -> "Attempt | None":
        """Return what is still open. After a clear answer, that is nothing.

        A service that is down now says nothing about a request that got lost before.
        """
        if isinstance(outcome, Unsure) or (isinstance(outcome, NotSaved) and self.unsure):
            return replace(self, sending=False, unsure=True)
        return None


def new_attempt(application: Mapping[str, Any]) -> Attempt:
    return Attempt(application, key=str(uuid4()))
