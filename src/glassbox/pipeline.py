"""Join the offline steps, from prepared data to a bundle.

The packages may not all import each other, so the command line and the demo meet them here.
"""

import json
import platform
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from itertools import product
from multiprocessing import get_context
from pathlib import Path
from statistics import mean, median
from typing import Any

import numpy as np
import pandas as pd

from glassbox.config import (
    FairnessLimits,
    FeatureRegistry,
    ModelSettings,
    PolicyAssumptions,
    PolicySettings,
    load_model_settings,
    load_policy_assumptions,
    parse_yaml,
)
from glassbox.data.records import git_state
from glassbox.domain import Lane, ScoreFlag
from glassbox.explain import explain_all, latest_status_decides, latest_status_share
from glassbox.explain.dice_comparison import (
    SECONDS_FOR_DICE,
    Case,
    compare_case,
    latest_inputs,
    summarise,
)
from glassbox.fairness.mitigation import OPTIONS, study_options
from glassbox.modeling.baselines import LOGISTIC, predict_baselines
from glassbox.modeling.benchmark import run_benchmarks
from glassbox.modeling.bundle import Bundle, CreditModel, Provenance, load_bundle, write_bundle
from glassbox.modeling.calibration import Method, compare_methods
from glassbox.modeling.dataset import Dataset, load_dataset
from glassbox.modeling.metrics import (
    Bin,
    Economics,
    Estimate,
    Floats,
    compare,
    measure,
    reliability,
    share,
)
from glassbox.modeling.reference import Flags, flag_unusual
from glassbox.modeling.tracking import log_run
from glassbox.modeling.train import TrainingResult, train
from glassbox.policy import decide, derive_policy
from glassbox.promotion import REPLAY_FILE, REPLAYED, expected_result

CANDIDATE = "lightgbm"
BENCHMARK_ROLE = "benchmark"  # Never deployable: promotion refuses this role
MITIGATION_ROLE = "mitigation"  # The same: what is chosen has to come from the training
MEASURED_ON = "policy"  # The only split besides `test` that nothing is fitted or tuned on
MARGINS = (0.05, 0.10, 0.15)
LOSSES = (0.30, 0.45, 0.60)
PACKAGES = ("lightgbm", "numpy", "pandas", "scikit-learn")


# What each process of the comparison with DiCE works with
_comparison: tuple[Bundle, pd.DataFrame, pd.DataFrame]


@dataclass(frozen=True)
class Configuration:
    """The configuration files, each read once, so a bundle holds exactly what was used."""

    registry_yaml: bytes
    registry: FeatureRegistry
    assumptions: PolicyAssumptions
    model: ModelSettings

    @property
    def economics(self) -> Economics:
        """Approve everybody below break-even. That needs no data, so it favours no model."""
        return _economics(self.assumptions)


@dataclass(frozen=True)
class LaneShare:
    """How many cases a lane holds, and how many of them defaulted."""

    rows: int
    share: float
    default_rate: Estimate | None


@dataclass(frozen=True)
class Candidate:
    """A trained model with everything that is known about it."""

    source: str
    configuration: Configuration
    data: Dataset
    result: TrainingResult
    ladder: Mapping[str, Mapping[str, Estimate]]  # From the constant prediction upwards
    gain: Mapping[str, Estimate]  # Of LightGBM over the logistic regression
    calibration: Mapping[str, Method]
    reliability: Sequence[Bin]
    policy: PolicySettings
    flags: Sequence[Flags]  # Of each case on the split that everything is measured on
    lanes: Mapping[Lane, LaneShare]
    sensitivity: Sequence[Mapping[str, Any]]
    latest_status: Mapping[str, float]

    @property
    def metrics(self) -> dict[str, Any]:
        """Return what `metrics.json` holds. Aggregates only."""
        _, target = self.data.rows(MEASURED_ON)
        return {
            "source": self.source,
            "measured_on": MEASURED_ON,
            "rows": len(target),
            "base_rate": float(target.mean()),
            "ladder": {name: _plain(metrics) for name, metrics in self.ladder.items()},
            "gain_over_logistic_regression": _plain(self.gain),
            "calibration": {name: asdict(method) for name, method in self.calibration.items()},
            "reliability": [asdict(one) for one in self.reliability],
            "policy": self.policy.model_dump(),
            "flags": {
                flag.value: sum(flag in found for found in self.flags) / len(self.flags)
                for flag in (ScoreFlag.DATA_QUALITY, ScoreFlag.OUT_OF_DISTRIBUTION)
            },
            "lanes": {lane.value: asdict(share) for lane, share in self.lanes.items()},
            "sensitivity": list(self.sensitivity),
            "latest_status": self.latest_status,
            "tuning": dict(self.result.tuned.parameters),
        }


def read_configuration(configs: Path) -> Configuration:
    """Read and check the files that decide about a model."""
    registry_yaml = (configs / "features.yaml").read_bytes()
    return Configuration(
        registry_yaml=registry_yaml,
        registry=parse_yaml(registry_yaml, FeatureRegistry, str(configs / "features.yaml")),
        assumptions=load_policy_assumptions(configs / "policy.yaml"),
        model=load_model_settings(configs / "model.yaml"),
    )


def train_candidate(source: str, folder: Path, configuration: Configuration) -> Candidate:
    """Train on the prepared data in this folder, and measure every step of the ladder."""
    data = load_dataset(folder, configuration.registry)
    result = train(data, configuration.model)
    features, target = data.rows(MEASURED_ON)
    predictions: dict[str, Floats] = {
        **predict_baselines(data, MEASURED_ON)[0],
        CANDIDATE: result.model.predict(features),
    }
    economics, seed = configuration.economics, configuration.model.seed
    scores = predictions[CANDIDATE].tolist()
    policy = derive_policy(scores, configuration.assumptions, MEASURED_ON)
    flags = flag_unusual(data.unlimited.loc[data.parts[MEASURED_ON]], result.reference)
    return Candidate(
        source=source,
        configuration=configuration,
        data=data,
        result=result,
        ladder={
            name: measure(target, probability, economics, seed=seed)
            for name, probability in predictions.items()
        },
        gain=compare(target, predictions[CANDIDATE], predictions[LOGISTIC], economics, seed=seed),
        calibration=compare_methods(result.model, data, MEASURED_ON, economics, seed=seed),
        reliability=reliability(target, predictions[CANDIDATE]),
        policy=policy,
        flags=flags,
        lanes=_lanes(scores, flags, target, policy),
        sensitivity=_sensitivity(scores, flags, target, configuration.assumptions),
        latest_status=_latest_status(result.model, features, policy),
    )


def price_restraint(
    source: str, folder: Path, bundle: Bundle, configuration: Configuration
) -> dict[str, Any]:
    """Compare a finished model with models that ignore the rules it follows. Aggregates only."""
    data = load_dataset(folder, bundle.model.registry)
    if bundle.manifest.data_sha256 != data.data_sha256:
        raise ValueError("the bundle was trained on other data")
    features, target = data.rows(MEASURED_ON)
    candidate = bundle.model.predict(features)
    economics, seed = _economics(bundle.policy), configuration.model.seed
    benchmarks = run_benchmarks(data, folder, configuration.model, MEASURED_ON)
    results: dict[str, Any] = {}
    for name, benchmark in benchmarks.items():
        metrics = measure(target, benchmark.probability, economics, seed=seed)
        log_run(
            name,
            data=data,
            source=source,
            role=BENCHMARK_ROLE,
            metrics=metrics,
            parameters={"seed": seed, **benchmark.parameters},
        )
        difference = compare(target, benchmark.probability, candidate, economics, seed=seed)
        results[name] = {"metrics": _plain(metrics), "minus_candidate": _plain(difference)}
    return {
        "source": source,
        "measured_on": MEASURED_ON,
        "rows": len(target),
        "candidate_model_sha256": bundle.manifest.files["model.txt"],
        "benchmarks": results,
    }


def compare_mitigations(
    source: str, folder: Path, model: Path, configuration: Configuration, limits: FairnessLimits
) -> dict[str, Any]:
    """Compare ways to reduce unfairness with a finished model. Aggregates only."""
    bundle = load_bundle(model)
    data = load_dataset(folder, bundle.model.registry)
    if bundle.manifest.data_sha256 != data.data_sha256:
        raise ValueError("the bundle was trained on other data")
    parameters = json.loads((model / "metrics.json").read_bytes())["tuning"]
    settings = configuration.model
    results = study_options(
        bundle,
        data,
        folder / "vault",
        parameters,
        settings,
        limits,
        source=source,
        part=MEASURED_ON,
    )
    for name, option in results["options"].items():
        gap = option["gaps"]["gender_and_age"]
        found = {"expected_profit": Estimate(**option["expected_profit"])}
        if gap:
            found["equal_opportunity_gap"] = Estimate(**gap["difference"])
        # In this role no option can be promoted, whether the service could use it or not.
        log_run(
            name,
            data=data,
            source=source,
            role=MITIGATION_ROLE,
            metrics=found,
            parameters={"seed": settings.seed, "obstacle": OPTIONS[name].obstacle or "none"},
        )
    return results


def compare_with_dice(source: str, folder: Path, bundle: Path, cases: int) -> dict[str, Any]:
    """Ask the grid and DiCE about the same customers who were not approved. Aggregates only."""
    model = load_bundle(bundle).manifest.files["model.txt"]
    # Several processes, because DiCE needs seconds for each case. New ones: a copy of a process
    # that has used LightGBM can wait forever for threads that were not copied.
    with ProcessPoolExecutor(
        mp_context=get_context("spawn"),
        initializer=_open_comparison,
        initargs=(folder, bundle),
    ) as pool:
        numbers = range(cases)
        results = list(pool.map(_compare_one, numbers, [cases] * cases))
    return {
        "source": source,
        "measured_on": MEASURED_ON,
        "candidate_model_sha256": model,
        "seconds_for_dice": SECONDS_FOR_DICE,
        **summarise(results),
    }


def _open_comparison(folder: Path, bundle_folder: Path) -> None:
    """Prepare one process. Each loads the bundle itself, because a model cannot be passed on."""
    bundle = load_bundle(bundle_folder)
    data = load_dataset(folder, bundle.model.registry)
    raw = data.raw.loc[data.parts[MEASURED_ON]]
    probabilities, _ = bundle.score(raw)
    training = data.raw.loc[data.parts["train"]]
    global _comparison
    _comparison = (bundle, raw[probabilities >= bundle.policy.t_low], latest_inputs(training))


def _compare_one(number: int, cases: int) -> Case:
    bundle, raw, usual = _comparison
    chosen = np.random.default_rng(0).choice(len(raw), cases, replace=False)[number]
    return compare_case(raw.iloc[[chosen]], bundle, usual, seed=0)


def write_candidate(candidate: Candidate, run: Path) -> Path:
    """Write the candidate into the folder of its run, and return its own folder.

    Beside it go the decisions of 100 customers, for the replay when it is promoted. They are
    named by their ID, so a run folder stays on the machine that holds the data.
    """
    git_sha, uncommitted_changes = git_state()
    folder = write_bundle(
        run,
        model=candidate.result.model,
        registry_yaml=candidate.configuration.registry_yaml,
        policy=candidate.policy,
        metrics=candidate.metrics,
        reference=candidate.result.reference,
        provenance=Provenance(
            created_at=datetime.now(UTC),
            git_sha=git_sha,
            uncommitted_changes=uncommitted_changes,
            data_sha256=candidate.data.data_sha256,
            versions={
                "python": platform.python_version(),
                **{package: version(package) for package in PACKAGES},
            },
        ),
    )
    (run / REPLAY_FILE).write_text(json.dumps(_sample_decisions(candidate)), encoding="utf-8")
    return folder


def _sample_decisions(candidate: Candidate) -> dict[str, Any]:
    """Take 100 customers and what the model in memory says about them."""
    features, _ = candidate.data.rows(MEASURED_ON)
    rows = sorted(
        np.random.default_rng(candidate.configuration.model.seed).choice(
            len(features), min(REPLAYED, len(features)), replace=False
        )
    )
    probabilities = candidate.result.model.predict(features)
    return {
        str(features.index[row]): expected_result(
            float(probabilities[row]),
            candidate.flags[row],
            decide(float(probabilities[row]), candidate.flags[row], candidate.policy),
        )
        for row in rows
    }


def _economics(assumptions: PolicyAssumptions) -> Economics:
    return Economics(assumptions.break_even, assumptions.margin, assumptions.loss_given_default)


def _lanes(
    scores: Sequence[float], flags: Sequence[Flags], target: Iterable[int], policy: PolicySettings
) -> dict[Lane, LaneShare]:
    """Count the cases in each lane, and the defaults among them."""
    outcomes: dict[Lane, list[int]] = {lane: [] for lane in Lane}
    for score, found, outcome in zip(scores, flags, target, strict=True):
        outcomes[decide(score, found, policy)].append(outcome)
    return {
        lane: LaneShare(
            rows=len(cases),
            share=len(cases) / len(scores),
            default_rate=share(sum(cases), len(cases)) if cases else None,
        )
        for lane, cases in outcomes.items()
    }


def _sensitivity(
    scores: Sequence[float],
    flags: Sequence[Flags],
    target: Iterable[int],
    assumptions: PolicyAssumptions,
) -> list[dict[str, Any]]:
    """Derive the policy again for other margins and losses, because both are assumptions."""
    labels, rows = list(target), []
    for margin, loss in product(MARGINS, LOSSES):
        assumed = assumptions.model_copy(update={"margin": margin, "loss_given_default": loss})
        try:
            policy = derive_policy(scores, assumed, MEASURED_ON)
        except ValueError:  # Break-even is so low that hardly anybody lies below it.
            continue
        lanes = _lanes(scores, flags, labels, policy)
        approved = lanes[Lane.AUTO_APPROVE].default_rate
        rows.append(
            {
                "margin": margin,
                "loss_given_default": loss,
                "break_even": policy.break_even,
                "t_low": policy.t_low,
                "t_high": policy.t_high,
                "shares": {lane.value: found.share for lane, found in lanes.items()},
                "default_rate_among_approved": approved and asdict(approved),
            }
        )
    return rows


def _latest_status(
    model: CreditModel, features: pd.DataFrame, policy: PolicySettings
) -> dict[str, float]:
    """Say how often the latest repayment status almost makes a proposed decline alone."""
    declined = features[model.predict(features) >= policy.t_high]
    explained = explain_all(model, declined)
    return {
        "median_share": median(latest_status_share(one) for one in explained),
        "proposed_declines_flagged": mean(latest_status_decides(one) for one in explained),
    }


def _plain(metrics: Mapping[str, Estimate]) -> dict[str, dict[str, float]]:
    return {name: asdict(estimate) for name, estimate in metrics.items()}
