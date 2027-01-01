"""Measure what the project gives up on purpose, and what it leans on: spec sections 1.5, 6.1, 8.2.

The models here use gender and age, or ignore the agreed directions. They exist to be measured and
nothing else. This module returns their probabilities and settings, never a model, so there is
nothing that somebody could put into a bundle.
"""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from glassbox.config import ModelSettings
from glassbox.data.audit_vault import add_protected
from glassbox.data.columns import ID, LABEL
from glassbox.data.files import CUSTOMERS
from glassbox.features import build_features
from glassbox.features.builder import ON_TIME
from glassbox.modeling.bundle import Calibrator
from glassbox.modeling.dataset import Dataset
from glassbox.modeling.metrics import Floats
from glassbox.modeling.train import calibrate, search

UNRESTRICTED = "unrestricted"
FREE_DIRECTIONS = "same_features_free_directions"
FREE_LIMIT_USE = "same_features_free_limit_use"
WITHOUT_LATEST_STATUS = "without_latest_status"
CATEGORIES = ("SEX", "EDUCATION", "MARRIAGE")


@dataclass(frozen=True)
class Benchmark:
    """What a model that must not be used predicts for one split."""

    probability: Floats
    parameters: dict[str, float]


def run_benchmarks(
    data: Dataset, folder: Path, settings: ModelSettings, part: str
) -> dict[str, Benchmark]:
    """Train each benchmark with the rows, search and calibration of the candidate."""
    directions = {feature.name: feature.monotone for feature in data.registry.features}
    free_limit_use = [
        0 if "limit_use" in name else direction for name, direction in directions.items()
    ]
    everything = _with_every_column(data, folder)
    without = _without_latest_status(data)
    jobs: dict[str, tuple[pd.DataFrame, Sequence[int]]] = {
        UNRESTRICTED: (everything, [0] * everything.shape[1]),
        FREE_DIRECTIONS: (data.features, [0] * len(directions)),
        FREE_LIMIT_USE: (data.features, free_limit_use),
        WITHOUT_LATEST_STATUS: (
            without,
            [directions[str(name)] for name in without.columns],
        ),
    }
    with ThreadPoolExecutor() as pool:
        runs = {
            name: pool.submit(_run, data, features, allowed, settings, part)
            for name, (features, allowed) in jobs.items()
        }
        return {name: run.result() for name, run in runs.items()}


def _with_every_column(data: Dataset, folder: Path) -> pd.DataFrame:
    """Add every raw column to the features, with the denied ones and those from the vault."""
    raw = pd.read_parquet(folder / "interim" / CUSTOMERS)
    # Only the rows that are used. Those of the `test` split stay out.
    ids = np.concatenate([index.to_numpy() for index in data.parts.values()])
    raw = add_protected(
        raw[raw[ID].isin(ids)].reset_index(drop=True),
        folder / "vault",
        reason="benchmark of the price of restraint",
    ).set_index(ID)
    raw = raw.drop(columns=[LABEL, "SAME_AS"])
    raw[list(CATEGORIES)] = raw[list(CATEGORIES)].astype("category")
    return data.features.loc[raw.index].join(raw)


def _without_latest_status(data: Dataset) -> pd.DataFrame:
    """Build the features as if the latest repayment status, `PAY_0`, was not known."""
    # On time in that month, so that the longest delay and the count come from the other five
    raw = data.raw.assign(PAY_0=ON_TIME)
    return build_features(raw, data.registry, data.limits).drop(columns="months_late")


def _run(
    data: Dataset,
    features: pd.DataFrame,
    directions: Sequence[int],
    settings: ModelSettings,
    part: str,
) -> Benchmark:
    def rows(name: str) -> tuple[pd.DataFrame, pd.Series]:
        ids = data.parts[name]
        return features.loc[ids], data.target.loc[ids]

    tuned = search(rows("train"), rows("valid"), directions, settings)
    calibrator: Calibrator = calibrate(tuned.booster, *rows("calib"))
    log_odds = np.asarray(tuned.booster.predict(rows(part)[0], raw_score=True), dtype="float64")
    return Benchmark(calibrator.apply(log_odds), dict(tuned.parameters))
