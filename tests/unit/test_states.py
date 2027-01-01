"""A case takes only the steps that are written down, and none of them declines by itself."""

from itertools import product

import pytest

from glassbox.domain import CaseState, Lane
from glassbox.policy import Action, TransitionError, first_action, next_state

ALLOWED = {
    ("scored", "approve_automatically", "final_approved"),
    ("scored", "send_to_person", "in_review"),
    ("in_review", "approve", "final_approved"),
    ("in_review", "decline", "final_declined"),
    ("final_declined", "contest", "contested"),
    ("contested", "overturn", "final_approved"),
    ("contested", "uphold", "final_upheld"),
}


@pytest.mark.parametrize(("state", "action"), list(product(CaseState, Action)))
def test_only_the_steps_of_the_specification_are_possible(state: CaseState, action: Action) -> None:
    reached = {after for before, does, after in ALLOWED if (before, does) == (state, action)}

    if reached:
        assert {next_state(state, action).value} == reached
    else:
        with pytest.raises(TransitionError, match=f"a case that is {state} cannot {action}"):
            next_state(state, action)


@pytest.mark.parametrize("state", [CaseState.FINAL_APPROVED, CaseState.FINAL_UPHELD])
def test_an_end_state_is_never_left(state: CaseState) -> None:
    for action in Action:
        with pytest.raises(TransitionError):
            next_state(state, action)


@pytest.mark.oversight
def test_every_way_to_a_decline_passes_a_review() -> None:
    before = {start for start, _, end in ALLOWED if end == "final_declined"}

    assert before == {"in_review"}
    assert {end for start, _, end in ALLOWED if start == "scored"} == {
        "final_approved",
        "in_review",
    }


@pytest.mark.oversight
@pytest.mark.parametrize("lane", Lane)
def test_the_system_approves_or_asks_a_person(lane: Lane) -> None:
    state = next_state(CaseState.SCORED, first_action(lane))

    automatic = lane is Lane.AUTO_APPROVE
    assert state is (CaseState.FINAL_APPROVED if automatic else CaseState.IN_REVIEW)
