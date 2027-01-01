"""The prepared customers as features, divided by the fixed splits: spec section 5.5."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from glassbox.config import FeatureRegistry
from glassbox.data.columns import ID, LABEL
from glassbox.data.prepare import CUSTOMERS, LINEAGE
from glassbox.data.splits import MANIFEST, load_split
from glassbox.features import Limits, build_features, check_features, learn_limits, winsorise

# `test` is missing on purpose. It is opened once per release candidate, and not from here.
PARTS = ("train", "valid", "calib", "policy")


@dataclass(frozen=True)
class Dataset:
    """Features and labels with the ID as index. Holds no gender, age or denied column."""

    registry: FeatureRegistry
    raw: pd.DataFrame  # Only the columns that the registry allows
    unlimited: pd.DataFrame  # The features before extreme values are cut
    features: pd.DataFrame
    target: pd.Series
    limits: Limits
    parts: Mapping[str, pd.Index]
    data_sha256: str
    splits_sha256: Mapping[str, str]

    def rows(self, part: str) -> tuple[pd.DataFrame, pd.Series]:
        """Return the features and the labels of one split."""
        return self.features.loc[self.parts[part]], self.target.loc[self.parts[part]]


def load_dataset(folder: Path, registry: FeatureRegistry) -> Dataset:
    """Read what `glassbox data prepare` wrote into this folder."""
    interim = folder / "interim"
    if not (interim / CUSTOMERS).exists():
        raise ValueError(f"{interim}: no prepared data. `glassbox data prepare` creates it")
    # Only these columns are read, so nothing else enters this process.
    table = pd.read_parquet(
        interim / CUSTOMERS, columns=[ID, LABEL, *registry.allowed_columns]
    ).set_index(ID)
    if not table[LABEL].isin([0, 1]).all():
        raise ValueError(f"{LABEL}: every row needs 0 or 1")
    parts = {name: load_split(folder / "splits", name) for name in PARTS}
    raw = table[list(registry.allowed_columns)]
    unlimited = build_features(raw, registry)
    check_features(unlimited, registry, "features")
    # From the training rows alone, so that nothing about the others reaches the model
    limits = learn_limits(unlimited.loc[parts["train"]], registry)
    described = json.loads((folder / "splits" / MANIFEST).read_text(encoding="utf-8"))["splits"]
    return Dataset(
        registry=registry,
        raw=raw,
        unlimited=unlimited,
        features=winsorise(unlimited, registry, limits),
        target=table[LABEL],
        limits=limits,
        parts=parts,
        data_sha256=json.loads((interim / LINEAGE).read_text(encoding="utf-8"))["sha256"],
        splits_sha256={name: described[name]["sha256"] for name in PARTS},
    )
