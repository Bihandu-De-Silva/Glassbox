"""Every step a case can take: spec section 7.3.

This table is the only place where the steps are written in code. The database repeats them in a
trigger, so that a fault here or in the API cannot take a step that is not allowed.
"""

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType

from glassbox.domain import CaseState, Lane


class Action(StrEnum):
    """What moves a case. Only the first two are taken by the system alone."""

    APPROVE_AUTOMATICALLY = "approve_automatically"
    SEND_TO_PERSON = "send_to_person"
    APPROVE = "approve"
    DECLINE = "decline"
    CONTEST = "contest"
    OVERTURN = "overturn"
    UPHOLD = "uphold"


class TransitionError(ValueError):
    """The case cannot take this step from where it stands."""


# A decline is reached from IN_REVIEW only, where a person looks at the case.
TRANSITIONS: Mapping[tuple[CaseState, Action], CaseState] = MappingProxyType(
    {
        (CaseState.SCORED, Action.APPROVE_AUTOMATICALLY): CaseState.FINAL_APPROVED,
        (CaseState.SCORED, Action.SEND_TO_PERSON): CaseState.IN_REVIEW,
        (CaseState.IN_REVIEW, Action.APPROVE): CaseState.FINAL_APPROVED,
        (CaseState.IN_REVIEW, Action.DECLINE): CaseState.FINAL_DECLINED,
        (CaseState.FINAL_DECLINED, Action.CONTEST): CaseState.CONTESTED,
        (CaseState.CONTESTED, Action.OVERTURN): CaseState.FINAL_APPROVED,
        (CaseState.CONTESTED, Action.UPHOLD): CaseState.FINAL_UPHELD,
    }
)


def next_state(state: CaseState, action: Action) -> CaseState:
    """Return where the action leads, or raise an error if it is not allowed from here."""
    try:
        return TRANSITIONS[state, action]
    except KeyError:
        raise TransitionError(f"a case that is {state} cannot {action}") from None


def first_action(lane: Lane) -> Action:
    """Say what the system does with a new case. It has no way to decline one."""
    if lane is Lane.AUTO_APPROVE:
        return Action.APPROVE_AUTOMATICALLY
    return Action.SEND_TO_PERSON
