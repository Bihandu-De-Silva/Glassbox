"""Unusual and incomplete cases are flagged, ordinary ones are not."""

import json

import numpy as np
import pandas as pd
import pytest
from training import CONFIGS, small_candidate

from glassbox.config import load_sample_accounts
from glassbox.domain import Lane, ScoreFlag
from glassbox.features import build_features, to_raw_columns
from glassbox.modeling.reference import (
    FEWEST_CUSTOMERS,
    UsualRange,
    describe_training,
    flag_unusual,
)
from glassbox.pipeline import Candidate
from glassbox.policy import decide


@pytest.fixture
def candidate() -> Candidate:
    return small_candidate()


def test_no_number_in_the_file_belongs_to_a_few_customers(candidate: Candidate) -> None:
    data, reference = candidate.data, candidate.result.reference
    training = data.unlimited.loc[data.parts["train"]]

    assert list(reference.features) == [feature.name for feature in data.registry.features]
    for name, usual in reference.features.items():
        assert isinstance(usual, UsualRange)
        values = training[name].dropna()
        # Whoever holds the lowest or highest value shares it or has at least nine beyond them.
        assert (values <= usual.low).sum() >= FEWEST_CUSTOMERS
        assert (values >= usual.high).sum() >= FEWEST_CUSTOMERS


def test_few_cases_are_unusual_and_all_of_them_go_to_a_person(candidate: Candidate) -> None:
    flagged = [bool(flags) for flags in candidate.flags]

    assert 0 < np.mean(flagged) < 0.05
    for flags in candidate.flags:
        assert not flags or decide(0, flags, candidate.policy) is Lane.BORDERLINE


def test_ordinary_accounts_are_not_flagged(candidate: Candidate) -> None:
    accounts = load_sample_accounts(CONFIGS / "sample_accounts.yaml").accounts
    raw = to_raw_columns(accounts.values())
    features = build_features(raw, candidate.data.registry)

    # The account that was never used lacks three features, which is normal.
    assert features.isna().any(axis=1).any()
    assert flag_unusual(features, candidate.result.reference) == [frozenset()] * len(accounts)


def test_a_value_beyond_the_usual_and_missing_values_are_flagged(candidate: Candidate) -> None:
    reference = candidate.result.reference
    usual = candidate.data.unlimited.median().to_frame().T
    limit_use = reference.features["limit_use"]
    assert isinstance(limit_use, UsualRange)

    at_the_edge = usual.assign(limit_use=limit_use.high)
    beyond = usual.assign(limit_use=limit_use.high + 0.01)
    incomplete = usual.copy()
    incomplete.iloc[0, :4] = np.nan

    assert flag_unusual(pd.concat([usual, at_the_edge, beyond, incomplete]), reference) == [
        frozenset(),
        frozenset(),
        frozenset({ScoreFlag.OUT_OF_DISTRIBUTION}),
        frozenset({ScoreFlag.DATA_QUALITY}),
    ]


def test_a_rare_group_is_left_out_of_the_file_and_flagged(candidate: Candidate) -> None:
    registry = candidate.data.registry
    colour = registry.features[0].model_copy(update={"name": "colour", "dtype": "category"})
    registry = registry.model_copy(update={"features": (colour,)})
    values = ["red"] * 60 + ["blue"] * 31 + ["green"] * (FEWEST_CUSTOMERS - 1)
    training = pd.DataFrame({"colour": pd.Categorical(values)})

    reference = describe_training(training, registry)

    assert "green" not in json.dumps(reference.model_dump())
    seen = pd.DataFrame({"colour": pd.Categorical(["red", "green", "white", None])})
    unusual = frozenset({ScoreFlag.OUT_OF_DISTRIBUTION})
    assert flag_unusual(seen, reference)[:3] == [frozenset(), unusual, unusual]
    assert flag_unusual(seen, reference)[3] == {ScoreFlag.DATA_QUALITY}
