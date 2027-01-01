"""Measure how a finished model treats groups. This opens the vault with gender and age."""

from pathlib import Path

import numpy as np

from glassbox.config import FairnessLimits
from glassbox.domain import FairnessReport
from glassbox.fairness.gate import judge
from glassbox.fairness.groups import open_groups
from glassbox.fairness.metrics import Measured, Origin, Predictions, measure_groups
from glassbox.modeling.bundle import Bundle
from glassbox.modeling.dataset import Dataset
from glassbox.policy import decide


def audit_model(
    bundle: Bundle,
    data: Dataset,
    vault: Path,
    *,
    source: str,
    part: str,
    seed: int,
    break_even: float | None = None,
) -> Measured:
    """Score the customers of one split as the service would, and compare the groups.

    `break_even` replaces the one of the bundle, so that two models are held to the same bar.
    """
    raw, target = data.raw.loc[data.parts[part]], data.rows(part)[1]
    probability, flags = bundle.score(raw)
    predictions = Predictions(
        target=np.asarray(target, dtype="int64"),
        probability=probability,
        lanes=[
            decide(float(risk), found, bundle.policy)
            for risk, found in zip(probability, flags, strict=True)
        ],
        break_even=bundle.policy.break_even if break_even is None else break_even,
    )
    reason = f"fairness of {bundle.manifest.bundle_id} on `{part}`"
    groups = open_groups(raw.index, vault, reason)
    origin = Origin(bundle.manifest.files["model.txt"], source, part)
    return measure_groups(predictions, groups, origin, seed=seed)


def judge_model(
    bundle: Bundle,
    data: Dataset,
    vault: Path,
    limits: FairnessLimits,
    active: Bundle | None = None,
    *,
    source: str,
    part: str,
    seed: int,
) -> FairnessReport:
    """Measure a model, and the active one on the same customers, and apply the limits."""
    measured = audit_model(bundle, data, vault, source=source, part=part, seed=seed)
    if active is None:
        return judge(measured, limits)
    # Its own registry may name other features, but it reads the same raw columns.
    before = audit_model(
        active,
        data,
        vault,
        source=source,
        part=part,
        seed=seed,
        break_even=bundle.policy.break_even,
    )
    return judge(measured, limits, before, active.manifest.bundle_id)
