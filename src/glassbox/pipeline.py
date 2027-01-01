"""Join the offline steps, from prepared data to a bundle.

The packages may not all import each other, so the command line and the demo meet them here.
"""

import platform
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

from glassbox.config import (
    FeatureRegistry,
    ModelSettings,
    PolicySettings,
    load_model_settings,
    parse_yaml,
)
from glassbox.data.records import git_state
from glassbox.modeling.baselines import LOGISTIC, predict_baselines
from glassbox.modeling.bundle import Provenance, write_bundle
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
)
from glassbox.modeling.train import TrainingResult, train

CANDIDATE = "lightgbm"
MEASURED_ON = "policy"  # The only split besides `test` that nothing is fitted or tuned on
PACKAGES = ("lightgbm", "numpy", "pandas", "scikit-learn")


@dataclass(frozen=True)
class Configuration:
    """The configuration files, each read once, so a bundle holds exactly what was used."""

    registry_yaml: bytes
    policy_yaml: bytes
    registry: FeatureRegistry
    policy: PolicySettings
    model: ModelSettings

    @property
    def economics(self) -> Economics:
        """Approve everybody below break-even. That needs no data, so it favours no model."""
        policy = self.policy
        return Economics(policy.break_even, policy.margin, policy.loss_given_default)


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
            "tuning": dict(self.result.tuned.parameters),
        }


def read_configuration(configs: Path) -> Configuration:
    """Read and check the files that decide about a model."""
    registry_yaml = (configs / "features.yaml").read_bytes()
    policy_yaml = (configs / "policy.yaml").read_bytes()
    return Configuration(
        registry_yaml=registry_yaml,
        policy_yaml=policy_yaml,
        registry=parse_yaml(registry_yaml, FeatureRegistry, str(configs / "features.yaml")),
        policy=parse_yaml(policy_yaml, PolicySettings, str(configs / "policy.yaml")),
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
    )


def write_candidate(candidate: Candidate, out: Path) -> Path:
    """Write the bundle and return its folder."""
    git_sha, uncommitted_changes = git_state()
    return write_bundle(
        out,
        model=candidate.result.model,
        registry_yaml=candidate.configuration.registry_yaml,
        policy_yaml=candidate.configuration.policy_yaml,
        metrics=candidate.metrics,
        reference_stats=candidate.result.reference_stats,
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


def _plain(metrics: Mapping[str, Estimate]) -> dict[str, dict[str, float]]:
    return {name: asdict(estimate) for name, estimate in metrics.items()}
