"""The splits are fixed, do not overlap, and the test split opens only for a stated reason."""

import json
from pathlib import Path

import pandas as pd
import pytest

from glassbox.config import ConfigError, DataSettings, DataSource, load_data_settings
from glassbox.data.clean import SAME_AS, clean
from glassbox.data.columns import ID, LABEL
from glassbox.data.prepare import prepare
from glassbox.data.splits import MANIFEST, SplitError, load_split, plan_splits, write_splits
from glassbox.data.synthetic import generate_customers, write_customers

DATA_FILE = Path(__file__).parents[2] / "configs/data.yaml"
SETTINGS = load_data_settings(DATA_FILE).splits
CUSTOMERS, _ = clean(generate_customers(rows=30_000, seed=0))  # As many as in the real file
SHA = "0" * 64
FILES = plan_splits(CUSTOMERS, SETTINGS, SHA)
PARTS = {
    name: [int(line) for line in FILES[f"{name}.txt"].splitlines()] for name in SETTINGS.shares
}


def settings_for(file: Path, folder: Path) -> DataSettings:
    """The committed settings, with a source of this test in place of the usual ones."""
    source = DataSource(file=file, folder=folder, how_to_get="ask")
    return load_data_settings(DATA_FILE).model_copy(update={"sources": {"test": source}})


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    write_splits(tmp_path / "splits", FILES)
    return tmp_path / "splits"


def test_splits_do_not_overlap_and_cover_every_row() -> None:
    everybody = [number for part in PARTS.values() for number in part]

    assert len(everybody) == len(set(everybody))
    assert set(everybody) == set(CUSTOMERS[ID])


def test_each_split_has_its_share_and_the_same_default_rate() -> None:
    by_id = CUSTOMERS.set_index(ID)[LABEL]

    for name, part in PARTS.items():
        assert len(part) / len(CUSTOMERS) == pytest.approx(SETTINGS.shares[name], abs=0.001)
        assert by_id[part].mean() == pytest.approx(by_id.mean(), abs=0.001), name


def test_equal_rows_stay_together() -> None:
    split_of = {number: name for name, part in PARTS.items() for number in part}
    splits = CUSTOMERS[ID].map(split_of).groupby(CUSTOMERS[SAME_AS]).nunique()

    assert (CUSTOMERS[SAME_AS] != CUSTOMERS[ID]).any()
    assert (splits == 1).all()


def test_only_the_seed_changes_a_split() -> None:
    shuffled = CUSTOMERS.sample(frac=1, random_state=1)

    assert plan_splits(shuffled, SETTINGS, SHA) == FILES
    other = plan_splits(CUSTOMERS, SETTINGS.model_copy(update={"seed": 1}), SHA)
    assert other["test.txt"] != FILES["test.txt"]


def test_saved_split_is_loaded_by_name(folder: Path) -> None:
    assert load_split(folder, "train").tolist() == PARTS["train"]
    with pytest.raises(SplitError, match="Choose one of train, valid, calib, policy, test"):
        load_split(folder, "holdout")


def test_changed_list_is_refused(folder: Path) -> None:
    path = folder / "policy.txt"
    path.write_text(path.read_text() + "1\n")

    with pytest.raises(SplitError, match=r"policy\.txt: does not match its hash"):
        load_split(folder, "policy")


@pytest.mark.parametrize("reason", [None, "", "  "])
def test_test_split_stays_closed_without_a_reason(folder: Path, reason: str | None) -> None:
    with pytest.raises(ValueError, match="stated reason"):
        load_split(folder, "test", reason=reason)

    assert not (folder / "test_openings.jsonl").exists()


def test_each_opening_of_the_test_split_is_logged(folder: Path) -> None:
    for reason in ("release candidate 1", "release candidate 2"):
        assert load_split(folder, "test", reason=reason).tolist() == PARTS["test"]

    lines = (folder / "test_openings.jsonl").read_text().splitlines()
    entries = [json.loads(line) for line in lines]
    assert [entry["reason"] for entry in entries] == ["release candidate 1", "release candidate 2"]
    assert all(len(entry["git_sha"]) == 40 and entry["opened_at"] for entry in entries)


def test_other_splits_never_replace_existing_ones(tmp_path: Path) -> None:
    file, out = tmp_path / "raw.csv", tmp_path / "out"
    write_customers(generate_customers(rows=500, seed=0), file)
    settings = settings_for(file, out)
    prepare(settings, "test")
    before = {path: path.read_bytes() for path in out.rglob("*") if path.is_file()}

    prepare(settings, "test")  # The same again is fine.
    seed = {"splits": settings.splits.model_copy(update={"seed": 1})}
    with pytest.raises(SplitError, match="never replaced"):
        prepare(settings.model_copy(update=seed), "test")
    write_customers(generate_customers(rows=500, seed=1), file)
    with pytest.raises(SplitError, match="never replaced"):
        prepare(settings, "test")

    assert {path: path.read_bytes() for path in out.rglob("*") if path.is_file()} == before


def test_interrupted_write_can_be_repeated(folder: Path) -> None:
    (folder / MANIFEST).unlink()
    (folder / "test.txt").write_text("1\n")
    with pytest.raises(SplitError, match="no splits"):
        load_split(folder, "train")

    write_splits(folder, FILES)

    assert pd.Index(PARTS["valid"], name=ID).equals(load_split(folder, "valid"))
    assert (folder / "test.txt").read_text() == FILES["test.txt"]


@pytest.mark.parametrize(
    ("old", "new"), [("test: 0.1", "test: 0.2"), ("test: 0.1", ""), ("test:", "holdout:")]
)
def test_shares_must_cover_every_row(tmp_path: Path, old: str, new: str) -> None:
    text = DATA_FILE.read_text(encoding="utf-8")
    assert old in text
    path = tmp_path / "data.yaml"
    path.write_text(text.replace(old, new), encoding="utf-8")

    with pytest.raises(ConfigError, match=r"data\.yaml: splits"):
        load_data_settings(path)
