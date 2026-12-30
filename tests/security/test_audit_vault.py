"""Threat T13 of the spec: gender and age stay in the vault.

Three independent tests protect the rule: the import contract in `test_module_boundaries.py`, the
registry and the builder in `test_features.py`, and the content of the files here.
"""

import json
from pathlib import Path

import pandas as pd
import pytest

from glassbox.config import DataSettings, DataSource, load_data_settings, load_feature_registry
from glassbox.data.audit_vault import add_protected
from glassbox.data.clean import SAME_AS
from glassbox.data.columns import ID, NAMES, PROTECTED
from glassbox.data.prepare import prepare
from glassbox.data.synthetic import generate_customers, write_customers

ROOT = Path(__file__).parents[2]
CUSTOMERS = generate_customers(rows=2_000, seed=0)

DATA_FILE = Path(__file__).parents[2] / "configs/data.yaml"


def settings_for(file: Path, folder: Path) -> DataSettings:
    """The committed settings, with a source of this test in place of the usual ones."""
    source = DataSource(file=file, folder=folder, how_to_get="ask")
    return load_data_settings(DATA_FILE).model_copy(update={"sources": {"test": source}})


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    file = tmp_path / "raw.csv"
    write_customers(CUSTOMERS, file)
    prepare(settings_for(file, tmp_path / "out"), "test")
    return tmp_path / "out"


def openings(folder: Path) -> list[dict[str, object]]:
    log = folder / "vault/openings.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def test_registry_and_vault_name_the_same_attributes() -> None:
    columns = load_feature_registry(ROOT / "configs/features.yaml").columns

    assert {name for name, c in columns.items() if c.status == "audit_only"} == set(PROTECTED)


def test_no_working_file_holds_a_protected_attribute_under_any_name(folder: Path) -> None:
    tables = list((folder / "interim").rglob("*.parquet"))

    assert tables
    for path in tables:
        table = pd.read_parquet(path)
        assert not set(PROTECTED) & set(table.columns)
        for name in table.columns:
            for protected in PROTECTED:
                assert not table[name].equals(CUSTOMERS[protected]), name
    for path in (folder / "interim").glob("*.json"):
        assert not any(f'"{name}"' in path.read_text(encoding="utf-8") for name in PROTECTED)


def test_every_other_column_stays_in_the_working_data(folder: Path) -> None:
    table = pd.read_parquet(folder / "interim/customers.parquet")

    assert set(table.columns) == {*NAMES.values(), SAME_AS} - set(PROTECTED)


def test_protected_attributes_come_back_for_the_right_people(folder: Path) -> None:
    some = CUSTOMERS[[ID]].sample(50, random_state=0)

    joined = add_protected(some, folder / "vault", reason="fairness report")

    expected = CUSTOMERS.loc[some.index, [ID, *PROTECTED]].reset_index(drop=True)
    pd.testing.assert_frame_equal(joined, expected)


def test_each_opening_is_logged_without_content(folder: Path) -> None:
    add_protected(CUSTOMERS[[ID]].head(7), folder / "vault", reason=" fairness report ")
    add_protected(CUSTOMERS[[ID]].head(1), folder / "vault", reason="mitigation study")

    first, second = openings(folder)

    assert first.keys() == {"opened_at", "reason", "git_sha", "rows"}
    assert (first["reason"], first["rows"]) == ("fairness report", 7)
    assert second["reason"] == "mitigation study"


def test_opening_without_a_reason_is_refused(folder: Path) -> None:
    with pytest.raises(ValueError, match="stated reason"):
        add_protected(CUSTOMERS[[ID]], folder / "vault", reason=" ")

    assert openings(folder) == []


def test_unknown_person_is_reported_without_the_id(folder: Path) -> None:
    unknown = pd.DataFrame({ID: [1, 4_711_471]})

    with pytest.raises(ValueError, match="1 rows have an ID that is not in the vault") as error:
        add_protected(unknown, folder / "vault", reason="test")

    assert "4711471" not in str(error.value)
