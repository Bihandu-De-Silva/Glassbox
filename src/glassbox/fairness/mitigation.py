"""Compare ways to make a model treat groups more equally: spec section 9.3.

Everything here is trained to be measured. This module returns numbers and settings, never a
model, and the study records its runs in a role that the promotion refuses. An option that is
chosen would have to be built into the training, and pass every gate from there.
"""

from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Self

import lightgbm as lgb
import numpy as np
import numpy.typing as npt
import pandas as pd
from sklearn.base import BaseEstimator
from sklearn.metrics import roc_auc_score

from glassbox.config import FairnessLimits, ModelSettings
from glassbox.domain import Attribute, Check, Comparison, GroupMetric, Lane
from glassbox.fairness.gate import judge
from glassbox.fairness.groups import open_groups
from glassbox.fairness.metrics import Measured, Origin, Predictions, measure_groups
from glassbox.modeling.bundle import Bundle, CreditModel
from glassbox.modeling.dataset import Dataset
from glassbox.modeling.metrics import Economics, Floats, compare, measure
from glassbox.modeling.train import calibrate, fit_once, search

GROUPED_BY = Attribute.GENDER_AND_AGE.value  # The finest groups, which include the others
PROXIES = 3  # A fifth of the features
BASELINE = "baseline"


@dataclass(frozen=True)
class Option:
    """One way, and whether the service could use it."""

    title: str
    needs_groups: str  # Where gender or age would be needed
    obstacle: str | None = None  # Why the service must never use it


OPTIONS: Mapping[str, Option] = {
    BASELINE: Option("Baseline with restricted features", "never"),
    "without_proxies": Option("Without the strongest proxies", "to find them"),
    "reweighed": Option("Reweighing", "in training"),
    "exponentiated_gradient": Option("Exponentiated gradient, one predictor", "in training"),
    "threshold_optimizer": Option(
        "Thresholds per group",
        "at every decision",
        "It needs gender and age at every decision, and treats people differently because of them",
    ),
}


@dataclass(frozen=True)
class Mitigated:
    """What one option predicts and approves in one split."""

    probability: Floats
    approved: npt.NDArray[np.bool_]
    details: Mapping[str, Any] = field(default_factory=dict)


def run_options(
    data: Dataset,
    vault: Path,
    model: CreditModel,
    parameters: Mapping[str, float],
    settings: ModelSettings,
    economics: Economics,
    part: str,
) -> dict[str, Mitigated]:
    """Train each option on `train` and apply it to `part`. This opens the vault.

    `model` is the baseline, and `parameters` are the settings that its search has found.
    """
    ids = np.concatenate([data.parts[name].to_numpy() for name in ("train", "calib", part)])
    groups = open_groups(pd.Index(np.unique(ids)), vault, "study of ways to reduce unfairness")
    study = _Study(data, groups, model, parameters, settings, economics, part)
    jobs = {
        "without_proxies": study.without_proxies,
        "reweighed": study.reweighed,
        "exponentiated_gradient": study.exponentiated_gradient,
    }
    with ThreadPoolExecutor() as pool:
        running = {name: pool.submit(job) for name, job in jobs.items()}
        results = {name: job.result() for name, job in running.items()}
    baseline = model.predict(data.rows(part)[0])
    results[BASELINE] = Mitigated(baseline, baseline < economics.threshold)
    results["threshold_optimizer"] = study.threshold_optimizer(baseline)
    return {name: results[name] for name in OPTIONS}


def study_options(
    bundle: Bundle,
    data: Dataset,
    vault: Path,
    parameters: Mapping[str, float],
    settings: ModelSettings,
    limits: FairnessLimits,
    *,
    source: str,
    part: str,
) -> dict[str, Any]:
    """Measure what each option gains and costs, on the same customers. Aggregates only."""
    policy, seed = bundle.policy, settings.seed
    economics = Economics(policy.break_even, policy.margin, policy.loss_given_default)
    found = run_options(data, vault, bundle.model, parameters, settings, economics, part)
    target = data.rows(part)[1].to_numpy(dtype="int64")
    groups = open_groups(data.parts[part], vault, "study of ways to reduce unfairness")
    origin = Origin(bundle.manifest.files["model.txt"], source, part)
    measured, options = {}, {}
    for name, result in found.items():
        measured[name] = measure_groups(
            Predictions(
                target,
                result.probability,
                [Lane.BORDERLINE] * len(target),  # Reviews are not part of the study.
                economics.threshold,
                result.approved,
            ),
            groups,
            origin,
            seed=seed,
        )
        report = judge(measured[name], limits)
        # Profit depends only on who is approved, so 0 and 1 stand for the two answers.
        answer, before = (np.where(one.approved, 0.0, 1.0) for one in (result, found[BASELINE]))
        profit = measure(target, answer, economics, seed=seed)["expected_profit"]
        gained = compare(target, answer, before, economics, seed=seed)["expected_profit"]
        options[name] = {
            "gaps": {
                one.attribute.value: _primary(one) for one in measured[name].result.comparisons
            },
            "gap_minus_baseline": _change(measured[name], measured[BASELINE]),
            "expected_profit": asdict(profit),
            "profit_minus_baseline": asdict(gained),
            "largest_calibration_gap": max(
                abs(check.value.value)
                for check in report.checks
                if check.check is Check.CALIBRATION and check.value
            ),
            "gate": report.result.value,
            "details": dict(result.details),
        }
    return {
        "source": source,
        "measured_on": part,
        "rows": len(target),
        "candidate_model_sha256": bundle.manifest.files["model.txt"],
        "limit": limits.equal_opportunity_difference_max,
        "options": options,
    }


def _primary(comparison: Comparison) -> dict[str, Any] | None:
    found = comparison.differences.get(GroupMetric.APPROVAL_AMONG_REPAID)
    return found.model_dump(mode="json") if found else None


def _change(option: Measured, baseline: Measured) -> dict[str, float] | None:
    """Compare the gaps between the finest groups, on the same resamples."""
    attribute = Attribute.GENDER_AND_AGE
    if attribute not in option.gaps:
        return None
    low, high = np.nanquantile(option.gaps[attribute] - baseline.gaps[attribute], [0.025, 0.975])
    now, before = (
        one.result.comparison(attribute).differences[GroupMetric.APPROVAL_AMONG_REPAID]
        for one in (option, baseline)
    )
    return {
        "value": now.difference.value - before.difference.value,
        "low": float(low),
        "high": float(high),
    }


def rank_proxies(features: pd.DataFrame, groups: pd.DataFrame) -> dict[str, float]:
    """Say how well each feature alone tells a group from all others, strongest first.

    0.5 is a guess, and 1 knows the group. The best of the two genders and three ages counts.
    """
    strength = {}
    for name in features.columns:
        values = features[name].fillna(features[name].min() - 1)
        found = [
            float(roc_auc_score(groups[attribute.value] == group, values))
            for attribute in (Attribute.GENDER, Attribute.AGE)
            for group in groups[attribute.value].unique()
        ]
        strength[str(name)] = max(max(one, 1 - one) for one in found)
    return dict(sorted(strength.items(), key=lambda item: -item[1]))


def weigh(target: pd.Series, group: pd.Series) -> pd.Series:
    """Weigh customers so that the default rate is the same in every group (Kamiran & Calders)."""
    rows = len(target)
    together = group.groupby([group, target]).transform("size")
    alone = group.groupby(group).transform("size") * target.groupby(target).transform("size")
    return (alone / rows / together).rename("weight")


class _Study:
    def __init__(
        self,
        data: Dataset,
        groups: pd.DataFrame,
        model: CreditModel,
        parameters: Mapping[str, float],
        settings: ModelSettings,
        economics: Economics,
        part: str,
    ) -> None:
        self.data, self.groups, self.settings = data, groups, settings
        self.model, self.parameters = model, parameters
        self.economics, self.part = economics, part
        self.directions = {one.name: one.monotone for one in data.registry.features}

    def without_proxies(self) -> Mitigated:
        features, _ = self.data.rows("train")
        strength = rank_proxies(features, self.groups.loc[features.index])
        removed = list(strength)[:PROXIES]
        kept = [name for name in self.directions if name not in removed]
        return self._tuned(kept, None, {"removed": {name: strength[name] for name in removed}})

    def reweighed(self) -> Mitigated:
        _, target = self.data.rows("train")
        weights = weigh(target, self.groups.loc[target.index, GROUPED_BY])
        details = {"lowest_weight": float(weights.min()), "highest_weight": float(weights.max())}
        return self._tuned(list(self.directions), weights, details)

    def exponentiated_gradient(self) -> Mitigated:
        """Train again and again with other weights until the groups are approved alike.

        The method ends with a mix of models and draws one for each decision, so two identical
        applicants could get different answers. Only the model with the largest share is kept.
        """
        # Here because only this study needs it
        from fairlearn.reductions import ErrorRate, ExponentiatedGradient, TruePositiveRateParity

        features, target = self.data.rows("train")
        # The positive outcome is to repay, so its true positive rate is the equal opportunity.
        costs = {"fp": self.economics.loss_given_default, "fn": self.economics.margin}
        mix = ExponentiatedGradient(
            _Approver(self.parameters, list(self.directions.values()), self.settings),
            constraints=TruePositiveRateParity(),
            objective=ErrorRate(costs=costs),
        )
        mix.fit(
            features,
            1 - target,
            sensitive_features=self.groups.loc[features.index, GROUPED_BY],
        )
        shares = mix.weights_
        chosen = mix.predictors_[int(shares.idxmax())]
        details = {"models_in_the_mix": int((shares > 0).sum()), "share": float(shares.max())}
        return self._calibrated(chosen.booster_, list(self.directions), details)

    def threshold_optimizer(self, baseline: Floats) -> Mitigated:
        """Choose a threshold for each group, only to show what could be reached."""
        from fairlearn.postprocessing import ThresholdOptimizer

        # A default costs several times what a customer who repays earns. Counting each customer
        # that many times makes the most accurate thresholds the most profitable ones.
        worth = Fraction(self.economics.margin / self.economics.loss_given_default)
        ratio = worth.limit_denominator(20)
        features, target = self.data.rows("calib")
        times = np.where(target == 1, ratio.denominator, ratio.numerator)
        scores = np.repeat(1 - self.model.predict(features), times)
        optimizer = ThresholdOptimizer(
            estimator=_Given(),
            constraints="true_positive_rate_parity",
            objective="accuracy_score",
            prefit=True,
            predict_method="predict",
        )
        optimizer.fit(
            scores.reshape(-1, 1),
            np.repeat(1 - target.to_numpy(), times),
            sensitive_features=np.repeat(
                self.groups.loc[features.index, GROUPED_BY].to_numpy(), times
            ),
        )
        customers = self.data.parts[self.part]
        approved = optimizer.predict(
            (1 - baseline).reshape(-1, 1),
            sensitive_features=self.groups.loc[customers, GROUPED_BY].to_numpy(),
            random_state=self.settings.seed,
        )
        return Mitigated(baseline, np.asarray(approved, dtype=bool))

    def _tuned(
        self, names: list[str], weights: pd.Series | None, details: Mapping[str, Any]
    ) -> Mitigated:
        """Search and calibrate exactly as for the candidate."""
        fitting, checking = self.data.rows("train"), self.data.rows("valid")
        directions = [self.directions[name] for name in names]
        tuned = search(
            (fitting[0][names], fitting[1]),
            (checking[0][names], checking[1]),
            directions,
            self.settings,
            weights,
        )
        return self._calibrated(tuned.booster, names, details)

    def _calibrated(
        self, booster: lgb.Booster, names: list[str], details: Mapping[str, Any]
    ) -> Mitigated:
        features, target = self.data.rows("calib")
        calibrator = calibrate(booster, features[names], target)
        measured = self.data.rows(self.part)[0][names]
        log_odds = np.asarray(booster.predict(measured, raw_score=True), dtype="float64")
        probability = calibrator.apply(log_odds)
        return Mitigated(probability, probability < self.economics.threshold, details)


class _Approver(BaseEstimator):
    """The candidate's kind of model, as Fairlearn calls it: 1 approves, and weights are given."""

    def __init__(
        self, parameters: Mapping[str, float], directions: Sequence[int], settings: ModelSettings
    ) -> None:
        self.parameters, self.directions, self.settings = parameters, directions, settings

    def fit(self, features: pd.DataFrame, repaid: pd.Series, sample_weight: Floats) -> Self:
        self.booster_ = fit_once(
            lgb.Dataset(features, 1 - np.asarray(repaid), weight=np.asarray(sample_weight)),
            self.parameters,
            self.directions,
            self.settings,
        )
        return self

    def predict(self, features: pd.DataFrame) -> npt.NDArray[np.int64]:
        # The weights already hold what each mistake costs, so the bar is in the middle.
        return (np.asarray(self.booster_.predict(features)) < 0.5).astype("int64")


class _Given(BaseEstimator):
    """Hands the scores through that it is given."""

    def fit(self) -> Self:  # Fairlearn asks for it and never calls it
        return self

    def __sklearn_is_fitted__(self) -> bool:
        return True

    def predict(self, scores: Floats) -> Floats:
        return scores[:, 0]
