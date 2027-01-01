"""Threat T4 of the spec: a changed bundle is refused before LightGBM sees it."""

import json
import os
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from policies import POLICY
from training import make_dataset, quick_settings

from glassbox.config import load_feature_registry
from glassbox.data.synthetic import generate_customers
from glassbox.features import build_features
from glassbox.modeling import bundle as bundles
from glassbox.modeling.bundle import BundleError, Provenance, load_bundle, write_bundle
from glassbox.modeling.train import TrainingResult, train

CONFIGS = Path(__file__).parents[2] / "configs"
REGISTRY = load_feature_registry(CONFIGS / "features.yaml")
CUSTOMERS = generate_customers(rows=100, seed=1)
FILES = [*bundles.CONTENT, bundles.MANIFEST]


@pytest.fixture(scope="module")
def trained(tmp_path_factory: pytest.TempPathFactory) -> TrainingResult:
    return train(make_dataset(tmp_path_factory.mktemp("data")), quick_settings())


def write(trained: TrainingResult, out: Path) -> Path:
    return write_bundle(
        out,
        model=trained.model,
        registry_yaml=(CONFIGS / "features.yaml").read_bytes(),
        policy=POLICY,
        metrics={"roc_auc": 0.7},
        reference=trained.reference,
        provenance=Provenance(
            created_at=datetime(2027, 2, 14, tzinfo=UTC),
            git_sha="a1b2c3d" + "0" * 33,
            uncommitted_changes=False,
            data_sha256="0" * 64,
            versions={"python": "3.12"},
        ),
    )


@pytest.fixture
def folder(trained: TrainingResult, tmp_path: Path) -> Path:
    return write(trained, tmp_path)


@pytest.fixture
def lightgbm_must_not_run(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object, **__: object) -> None:
        pytest.fail("LightGBM was called")

    monkeypatch.setattr(bundles.lgb, "Booster", refuse)


def rewrite_manifest(folder: Path, change: Callable[[dict[str, Any]], object]) -> None:
    """Change the manifest and give it a correct hash of its own, as an attacker could."""
    path = folder / bundles.MANIFEST
    values = json.loads(path.read_bytes())
    del values["manifest_sha256"]
    change(values)
    values["manifest_sha256"] = bundles._sha256(bundles._json(values))
    path.write_bytes(bundles._json(values))


def test_loaded_bundle_gives_the_same_probabilities(trained: TrainingResult, folder: Path) -> None:
    raw = CUSTOMERS[list(REGISTRY.allowed_columns)]

    loaded = load_bundle(folder)

    assert folder.name == loaded.manifest.bundle_id == "2027-02-14_a1b2c3d"
    np.testing.assert_array_equal(loaded.model.score(raw), trained.model.score(raw))
    # One applicant at a time, as in the service
    np.testing.assert_array_equal(loaded.model.score(raw.iloc[[7]]), trained.model.score(raw)[[7]])
    assert loaded.policy.version


def test_features_in_another_order_are_refused(folder: Path) -> None:
    features = build_features(CUSTOMERS[list(REGISTRY.allowed_columns)], REGISTRY)

    with pytest.raises(bundles.lgb.basic.LightGBMError):
        load_bundle(folder).model.predict(features[features.columns[::-1]])


@pytest.mark.usefixtures("lightgbm_must_not_run")
@pytest.mark.parametrize("name", FILES)
def test_one_changed_byte_stops_loading_and_names_the_file(folder: Path, name: str) -> None:
    path = folder / name
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 1
    path.write_bytes(data)

    with pytest.raises(BundleError, match=name):
        load_bundle(folder)


@pytest.mark.usefixtures("lightgbm_must_not_run")
def test_no_byte_of_the_manifest_can_change_unnoticed(folder: Path) -> None:
    path = folder / bundles.MANIFEST
    original = path.read_bytes()

    for position in range(len(original)):
        data = bytearray(original)
        data[position] ^= 1
        with pytest.raises(BundleError, match=bundles.MANIFEST):
            bundles._parse_manifest(bytes(data), path)


@pytest.mark.usefixtures("lightgbm_must_not_run")
@pytest.mark.parametrize("name", FILES)
def test_missing_file_is_refused(folder: Path, name: str) -> None:
    (folder / name).unlink()

    with pytest.raises(BundleError, match=f"missing {name}"):
        load_bundle(folder)


@pytest.mark.usefixtures("lightgbm_must_not_run")
def test_extra_file_is_refused(folder: Path) -> None:
    (folder / "model.pkl").touch()

    with pytest.raises(BundleError, match=r"unexpected model\.pkl"):
        load_bundle(folder)


@pytest.mark.usefixtures("lightgbm_must_not_run")
def test_path_that_leaves_the_folder_is_refused(folder: Path) -> None:
    shutil.copy(folder / "model.txt", folder.parent / "model.txt")
    rewrite_manifest(
        folder, lambda values: values["files"].update({"../model.txt": bundles._sha256(b"")})
    )

    with pytest.raises(BundleError, match=r"manifest\.json: wrong file list \(\.\./model\.txt\)"):
        load_bundle(folder)


@pytest.mark.usefixtures("lightgbm_must_not_run")
def test_link_that_leaves_the_folder_is_refused(folder: Path) -> None:
    outside = shutil.move(folder / "model.txt", folder.parent / "model.txt")
    try:
        os.symlink(outside, folder / "model.txt")
    except OSError:
        pytest.skip("Windows allows links only in developer mode or as administrator")

    with pytest.raises(BundleError, match=r"model\.txt: not a regular file"):
        load_bundle(folder)


@pytest.mark.usefixtures("lightgbm_must_not_run")
def test_manifest_that_lists_too_little_is_refused(folder: Path) -> None:
    rewrite_manifest(folder, lambda values: values["files"].pop("model.txt"))

    with pytest.raises(BundleError, match=r"wrong file list \(model\.txt\)"):
        load_bundle(folder)


@pytest.mark.parametrize("content", [b"", b"[]", b"{}", b"\xff", b"not json"])
def test_manifest_that_is_not_one_is_refused(folder: Path, content: bytes) -> None:
    (folder / bundles.MANIFEST).write_bytes(content)

    with pytest.raises(BundleError, match="not a valid manifest"):
        load_bundle(folder)


def test_model_and_registry_that_do_not_belong_together_are_refused(folder: Path) -> None:
    path = folder / "features.yaml"
    path.write_bytes(path.read_bytes().replace(b"name: limit_use", b"name: other"))
    digest = bundles._sha256(path.read_bytes())
    rewrite_manifest(folder, lambda values: values["files"].update({"features.yaml": digest}))

    with pytest.raises(BundleError, match="list different features"):
        load_bundle(folder)


def test_limits_of_other_features_are_refused(folder: Path) -> None:
    path = folder / "limits.json"
    path.write_bytes(path.read_bytes().replace(b'"limit_use"', b'"other"'))
    digest = bundles._sha256(path.read_bytes())
    rewrite_manifest(folder, lambda values: values["files"].update({"limits.json": digest}))

    with pytest.raises(BundleError, match=r"limits\.json and features\.yaml list different"):
        load_bundle(folder)


def test_reference_of_other_features_is_refused(folder: Path) -> None:
    path = folder / "reference_stats.json"
    path.write_bytes(path.read_bytes().replace(b'"limit_use"', b'"other"'))
    digest = bundles._sha256(path.read_bytes())
    rewrite_manifest(
        folder, lambda values: values["files"].update({"reference_stats.json": digest})
    )

    with pytest.raises(BundleError, match=r"reference_stats\.json and features\.yaml list"):
        load_bundle(folder)


def test_folder_that_does_not_exist_is_refused(tmp_path: Path) -> None:
    with pytest.raises(BundleError, match="no bundle folder"):
        load_bundle(tmp_path / "none")


def test_existing_bundle_is_never_replaced(trained: TrainingResult, folder: Path) -> None:
    before = {path.name: path.read_bytes() for path in folder.iterdir()}

    with pytest.raises(BundleError, match="already exists"):
        write(trained, folder.parent)

    assert {path.name: path.read_bytes() for path in folder.iterdir()} == before
