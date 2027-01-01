"""Training is reproducible, uses separate rows for each step and never sees gender or age."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from training import make_dataset, prepare_customers, quick_configuration, quick_settings

from glassbox.data.columns import ID, LABEL
from glassbox.data.splits import load_split
from glassbox.data.synthetic import generate_customers
from glassbox.modeling import dataset as datasets
from glassbox.modeling import train as training
from glassbox.modeling.dataset import Dataset, load_dataset

REGISTRY = quick_configuration().registry
SETTINGS = quick_settings()
CUSTOMERS = generate_customers(rows=6_000, seed=0)


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> Dataset:
    return make_dataset(tmp_path_factory.mktemp("data"))


@pytest.fixture(scope="module")
def result(data: Dataset) -> training.TrainingResult:
    return training.train(data, SETTINGS)


def model_file(result: training.TrainingResult) -> str:
    return result.model.booster.model_to_string()


def test_same_seed_gives_the_same_model_and_another_seed_does_not(
    data: Dataset, result: training.TrainingResult
) -> None:
    again = training.train(data, SETTINGS)
    other = training.train(data, SETTINGS.model_copy(update={"seed": 1}))

    assert model_file(again) == model_file(result)
    assert again.model.calibrator == result.model.calibrator
    assert model_file(other) != model_file(result)


def test_the_search_keeps_the_combination_with_the_lowest_log_loss(
    data: Dataset, result: training.TrainingResult
) -> None:
    one = SETTINGS.model_copy(update={"search": SETTINGS.search.model_copy(update={"trials": 1})})
    features, target = data.rows("valid")
    probability = np.asarray(result.model.booster.predict(features))

    # The trees after the best round are gone: the file alone gives the loss of the search.
    loss = -np.log(np.where(target == 1, probability, 1 - probability)).mean()
    assert loss == pytest.approx(result.tuned.valid_log_loss)
    assert result.tuned.valid_log_loss <= training.train(data, one).tuned.valid_log_loss
    assert result.model.booster.num_trees() == result.tuned.parameters["rounds"]


def test_rows_for_calibration_reach_the_calibrator_but_not_the_booster(
    data: Dataset, result: training.TrainingResult
) -> None:
    target = data.target.copy()
    calib = data.parts["calib"]
    target.loc[calib] = np.where(np.arange(len(calib)) % 10 == 0, 1, target.loc[calib])

    other = training.train(replace(data, target=target), SETTINGS)

    assert model_file(other) == model_file(result)
    assert other.model.calibrator != result.model.calibrator


def test_rows_for_measuring_change_nothing(data: Dataset, result: training.TrainingResult) -> None:
    target = data.target.copy()
    target.loc[data.parts["policy"]] = 1 - target.loc[data.parts["policy"]]

    other = training.train(replace(data, target=target), SETTINGS)

    assert model_file(other) == model_file(result)
    assert other.model.calibrator == result.model.calibrator


def test_limits_for_extreme_values_come_from_the_training_rows_alone(
    data: Dataset, tmp_path: Path
) -> None:
    folder = prepare_customers(tmp_path, CUSTOMERS)
    parts = {name: load_split(folder / "splits", name) for name in datasets.PARTS}
    path = folder / "interim/customers.parquet"
    table = pd.read_parquet(path)

    def limits_after_changing(ids: pd.Index) -> object:
        changed = table.copy()
        chosen = changed[ID].isin(ids)
        changed.loc[chosen, "BILL_AMT1"] = 3 * changed.loc[chosen, "LIMIT_BAL"]
        changed.to_parquet(path)
        return load_dataset(folder, REGISTRY).limits

    others = parts["valid"].union(parts["calib"]).union(parts["policy"])
    assert limits_after_changing(others) == data.limits
    assert limits_after_changing(parts["train"][:300]) != data.limits


def test_an_extreme_value_scores_like_the_limit(result: training.TrainingResult) -> None:
    usual = CUSTOMERS[list(REGISTRY.allowed_columns)].head(1)
    # Both are beyond the limits of every feature that uses this bill.
    at_once = [usual.assign(BILL_AMT1=usual["LIMIT_BAL"] * use) for use in (12, 15)]

    assert result.model.score(at_once[0]) == result.model.score(at_once[1])


def test_data_outside_the_registered_ranges_is_not_trained_on(
    tmp_path: Path,
) -> None:
    folder = prepare_customers(tmp_path, CUSTOMERS)
    path = folder / "interim/customers.parquet"
    table = pd.read_parquet(path)
    table.loc[:2, "BILL_AMT1"] = 10**8
    table.to_parquet(path)

    with pytest.raises(ValueError, match=r"features: limit_use: must be from -10 to 20 \(3 rows\)"):
        load_dataset(folder, REGISTRY)


def test_calibrated_probabilities_match_the_observed_rate(result: training.TrainingResult) -> None:
    unseen = generate_customers(rows=20_000, seed=1)
    probability = result.model.score(unseen[list(REGISTRY.allowed_columns)])

    assert ((probability > 0) & (probability < 1)).all()
    assert probability.mean() == pytest.approx(unseen[LABEL].mean(), abs=0.02)


def test_risk_never_moves_against_the_registered_direction(
    data: Dataset, result: training.TrainingResult
) -> None:
    rng = np.random.default_rng(0)
    cases = data.features.sample(20, random_state=0)
    for feature in REGISTRY.features:
        if feature.monotone == 0:
            continue
        low, high = (float(value) for value in feature.valid_range)
        values = np.sort(rng.uniform(low, high, 50))
        for _, case in cases.iterrows():
            grid = pd.DataFrame([case] * len(values)).astype(data.features.dtypes)
            grid[feature.name] = values

            steps = np.diff(result.model.predict(grid))

            assert (steps * feature.monotone >= 0).all(), feature.name


def test_no_protected_or_denied_column_is_read_or_in_the_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = prepare_customers(tmp_path, CUSTOMERS)
    asked: list[str] = []
    read = pd.read_parquet

    def spy(path: Path, columns: list[str]) -> pd.DataFrame:
        asked.extend(columns)
        return read(path, columns=columns)

    monkeypatch.setattr(datasets.pd, "read_parquet", spy)

    data = load_dataset(folder, REGISTRY)

    assert set(asked) == {ID, LABEL, *REGISTRY.allowed_columns}
    assert not {"SEX", "AGE", "EDUCATION", "MARRIAGE"} & set(asked)
    text = model_file(training.train(data, SETTINGS))
    names = next(line for line in text.splitlines() if line.startswith("feature_names="))
    assert names.removeprefix("feature_names=").split() == [f.name for f in REGISTRY.features]


def test_reference_stats_describe_every_feature(result: training.TrainingResult) -> None:
    stats = result.reference_stats

    assert list(stats) == [feature.name for feature in REGISTRY.features]
    assert stats["limit_use"]["p01"] < stats["limit_use"]["p99"]


def test_model_that_ranks_backwards_is_refused(
    data: Dataset, result: training.TrainingResult
) -> None:
    features, target = data.rows("calib")

    with pytest.raises(ValueError, match="better than chance"):
        training._calibrate(result.model.booster, features, 1 - target)
