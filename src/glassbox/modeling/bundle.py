"""Write and load model bundles: spec section 6.4 and ADR-002.

The loader reads each file once, checks every hash and parses the bytes it checked. LightGBM can be
harmed by a crafted model file, so it sees nothing before that. The hashes detect a change. They do
not prove who made the bundle.
"""

import hashlib
import json
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any, Self

import lightgbm as lgb
import numpy as np
import numpy.typing as npt
import pandas as pd
import yaml
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from glassbox.config import FeatureRegistry, PolicySettings, parse_yaml
from glassbox.domain import FairnessReport, GateResult
from glassbox.features import Limits, build_features, winsorise
from glassbox.modeling.reference import Flags, TrainingReference, flag_unusual

MANIFEST = "manifest.json"
CONTENT = (
    "calibrator.json",
    "features.yaml",
    "limits.json",
    "metrics.json",
    "model.txt",
    "policy.yaml",
    "reference_stats.json",
)
FAIRNESS = "fairness.json"  # Only a promoted bundle has it, because the promotion measures it.

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class BundleError(ValueError):
    """A bundle is incomplete or was changed. The message names the file."""


class _Entry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class Calibrator(_Entry):
    """A sigmoid that turns the log-odds of the model into a calibrated probability."""

    slope: float = Field(gt=0)  # Zero or less would lose or reverse the ranking of applicants.
    intercept: float

    def apply(self, log_odds: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        return 1 / (1 + np.exp(-(self.slope * log_odds + self.intercept)))


class LimitTable(_Entry):
    """The lowest and highest value of each feature whose extreme values are cut."""

    limits: dict[str, tuple[float, float]]


class Provenance(_Entry):
    """Where a bundle comes from."""

    created_at: AwareDatetime
    git_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    uncommitted_changes: bool  # If true, the commit alone does not reproduce the bundle.
    data_sha256: Sha256
    versions: dict[str, str]


class Gate(_Entry):
    """One check that a candidate has to pass."""

    name: str
    value: str
    limit: str
    result: GateResult


class Promotion(_Entry):
    """Who may use this bundle, and why somebody decided so."""

    promoted_at: AwareDatetime
    rationale: str = Field(min_length=1)
    gates: tuple[Gate, ...] = Field(min_length=1)
    source: str  # Real or invented customers
    explanation_checks: dict[str, int]  # How many explanations were checked, and what was wrong
    warnings: tuple[str, ...] = ()
    acknowledgement: str | None = None  # What somebody wrote about the warnings
    demo_only: bool

    @model_validator(mode="after")
    def _warnings_are_acknowledged(self) -> Self:
        if self.warnings and not (self.acknowledgement or "").strip():
            raise ValueError("a warning needs a written acknowledgement")
        return self


class Manifest(Provenance):
    bundle_id: str = Field(min_length=1)
    promotion: Promotion | None = None  # A candidate has none, and the service refuses it.
    files: dict[str, Sha256]

    @property
    def content(self) -> tuple[str, ...]:
        """The files that have to be there besides the manifest."""
        return CONTENT if self.promotion is None else (*CONTENT, FAIRNESS)


@dataclass(frozen=True)
class CreditModel:
    booster: lgb.Booster
    calibrator: Calibrator
    registry: FeatureRegistry
    limits: Limits

    def score(self, raw: pd.DataFrame) -> npt.NDArray[np.float64]:
        """Build the features of raw rows as in training, and return their probabilities."""
        return self.predict(build_features(raw, self.registry, self.limits))

    def predict(self, features: pd.DataFrame) -> npt.NDArray[np.float64]:
        """Return the calibrated probability of default for each row of winsorised features."""
        # LightGBM goes by position, so a table in another order must be refused.
        log_odds = self.booster.predict(features, raw_score=True, validate_features=True)
        return self.calibrator.apply(np.asarray(log_odds, dtype="float64"))


@dataclass(frozen=True)
class Bundle:
    manifest: Manifest
    model: CreditModel
    policy: PolicySettings
    reference: TrainingReference
    fairness: FairnessReport | None  # Missing in a candidate
    metrics: Mapping[str, Any]  # What was measured offline, for people to read

    def score(self, raw: pd.DataFrame) -> tuple[npt.NDArray[np.float64], list[Flags]]:
        """Return the probability and the flags of each raw row. The service calls nothing else."""
        # Before extreme values are cut, because afterwards nothing would be unusual any more
        features = build_features(raw, self.model.registry)
        cut = winsorise(features, self.model.registry, self.model.limits)
        return self.model.predict(cut), flag_unusual(features, self.reference)


def write_bundle(
    out: Path,
    *,
    model: CreditModel,
    registry_yaml: bytes,
    policy: PolicySettings,
    metrics: Mapping[str, Any],
    reference: TrainingReference,
    provenance: Provenance,
) -> Path:
    """Write a new candidate inside `out` and return its folder. The service does not load it."""
    names = [feature.name for feature in model.registry.features]
    if model.booster.feature_name() != names:
        raise BundleError("the model uses other features than the registry allows")
    content = {
        "calibrator.json": _json(model.calibrator.model_dump()),
        "features.yaml": registry_yaml,
        "limits.json": _json(LimitTable(limits=dict(model.limits)).model_dump()),
        "metrics.json": _json(metrics),
        "model.txt": model.booster.model_to_string().encode(),
        "policy.yaml": yaml.safe_dump(policy.model_dump(), sort_keys=False).encode(),
        "reference_stats.json": _json(reference.model_dump()),
    }
    manifest = Manifest(
        **provenance.model_dump(),
        bundle_id=_bundle_id(provenance.created_at, provenance.git_sha),
        files={name: _sha256(content[name]) for name in CONTENT},
    )
    with _unfinished(out, manifest.bundle_id) as staged:
        _write(staged, content, manifest)
    return out / manifest.bundle_id


def finish_bundle(
    candidate: Path, out: Path, judge: Callable[[Bundle], tuple[Promotion, FairnessReport]]
) -> Path:
    """Copy a candidate into `out` with its promotion, which `judge` decides from the copy.

    The copy gets its name only when it is complete, so an interruption leaves no half of one.
    """
    manifest, content = _read_verified(candidate)
    if manifest.promotion is not None:
        raise BundleError(f"{candidate}: promoted already")
    with _unfinished(out, manifest.bundle_id) as staged:
        _write(staged, content, manifest)
        promotion, fairness = judge(load_bundle(staged))
        added = {FAIRNESS: _json(fairness.model_dump(mode="json"))}
        files = manifest.files | {FAIRNESS: _sha256(added[FAIRNESS])}
        finished = manifest.model_copy(update={"promotion": promotion, "files": files})
        _write(staged, added, finished)
        load_bundle(staged)
    return out / manifest.bundle_id


@contextmanager
def _unfinished(out: Path, name: str) -> Iterator[Path]:
    """Give a folder to write into, and move it to its place if nothing went wrong."""
    folder = out / name
    if folder.exists():
        raise BundleError(f"{folder}: already exists, and a bundle is never replaced")
    out.mkdir(parents=True, exist_ok=True)
    # The service ignores names with a dot, should a power cut leave one behind.
    with TemporaryDirectory(dir=out, prefix=".unfinished-", ignore_cleanup_errors=True) as place:
        staged = Path(place) / name
        staged.mkdir()
        yield staged
        staged.rename(folder)


def _write(folder: Path, content: Mapping[str, bytes], manifest: Manifest) -> None:
    for name, data in {**content, MANIFEST: _manifest_json(manifest)}.items():
        (folder / name).write_bytes(data)


def load_bundle(folder: Path) -> Bundle:
    """Check the file list and every hash, and only then open the model."""
    manifest, content = _read_verified(folder)
    registry = parse_yaml(content["features.yaml"], FeatureRegistry, str(folder / "features.yaml"))
    policy = parse_yaml(content["policy.yaml"], PolicySettings, str(folder / "policy.yaml"))
    calibrator = Calibrator.model_validate_json(content["calibrator.json"])
    booster = lgb.Booster(model_str=content["model.txt"].decode())
    if booster.feature_name() != [feature.name for feature in registry.features]:
        raise BundleError(f"{folder}: model.txt and features.yaml list different features")
    limits = LimitTable.model_validate_json(content["limits.json"]).limits
    if set(limits) != set(registry.winsorised):
        raise BundleError(f"{folder}: limits.json and features.yaml list different features")
    reference = TrainingReference.model_validate_json(content["reference_stats.json"])
    if set(reference.features) != set(booster.feature_name()):
        raise BundleError(
            f"{folder}: reference_stats.json and features.yaml list different features"
        )
    fairness = None
    if manifest.promotion is not None:
        fairness = FairnessReport.model_validate_json(content[FAIRNESS])
        if fairness.measurement.model_sha256 != manifest.files["model.txt"]:
            raise BundleError(f"{folder / FAIRNESS}: was measured with another model")
    model = CreditModel(booster, calibrator, registry, limits)
    metrics = json.loads(content["metrics.json"])
    return Bundle(manifest, model, policy, reference, fairness, metrics)


def require_usable(bundle: Bundle, *, demo: bool) -> None:
    """Refuse a bundle that nobody promoted, or that was promoted for the demo only."""
    promotion = bundle.manifest.promotion
    if promotion is None:
        raise BundleError(
            f"{bundle.manifest.bundle_id}: only a candidate. `glassbox model promote` checks it"
        )
    if promotion.demo_only and not demo:
        raise BundleError(
            f"{bundle.manifest.bundle_id}: for demo use only, so it needs GLASSBOX_ENV=demo"
        )


def _read_verified(folder: Path) -> tuple[Manifest, dict[str, bytes]]:
    if not folder.is_dir():
        raise BundleError(f"{folder}: no bundle folder")
    present = {path.name for path in folder.iterdir()}
    if MANIFEST not in present:
        raise BundleError(f"{folder}: missing {MANIFEST}")
    _require_file(folder / MANIFEST)
    manifest = _parse_manifest((folder / MANIFEST).read_bytes(), folder / MANIFEST)
    expected = {*manifest.content, MANIFEST}
    if missing := sorted(expected - present):
        raise BundleError(f"{folder}: missing {', '.join(missing)}")
    if extra := sorted(present - expected):
        raise BundleError(f"{folder}: unexpected {', '.join(extra)}")
    for name in sorted(expected):
        _require_file(folder / name)
    if wrong := sorted(manifest.files.keys() ^ set(manifest.content)):
        raise BundleError(f"{folder / MANIFEST}: wrong file list ({', '.join(wrong)})")
    content = {name: (folder / name).read_bytes() for name in manifest.content}
    for name, data in content.items():
        if _sha256(data) != manifest.files[name]:
            raise BundleError(f"{folder / name}: does not match its hash in the manifest")
    return manifest, content


def _require_file(path: Path) -> None:
    # A link could point out of the folder.
    if path.is_symlink() or not path.is_file():
        raise BundleError(f"{path}: not a regular file")


def _parse_manifest(data: bytes, path: Path) -> Manifest:
    """Read a manifest that is, byte for byte, what `_manifest_json` writes."""
    try:
        values = json.loads(data)
        del values["manifest_sha256"]
        manifest = Manifest.model_validate(values)
    except (KeyError, TypeError, ValueError):
        raise BundleError(f"{path}: not a valid manifest") from None
    if _manifest_json(manifest) != data:
        raise BundleError(f"{path}: does not match its own hash")
    return manifest


def _manifest_json(manifest: Manifest) -> bytes:
    """The manifest cannot list its own file hash, so it carries the hash of its other fields."""
    values = manifest.model_dump(mode="json")
    return _json({**values, "manifest_sha256": _sha256(_json(values))})


def _bundle_id(created_at: datetime, git_sha: str) -> str:
    return f"{created_at:%Y-%m-%d}_{git_sha[:7]}"


def _json(values: Mapping[str, Any]) -> bytes:
    return (json.dumps(values, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
