"""A raw file is checked rule by rule, and no error repeats what it holds."""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from glassbox.cli import app
from glassbox.config import DataSettings, DataSource, load_data_settings
from glassbox.data.columns import BILLS, ID, LABEL, NAMES
from glassbox.data.prepare import prepare
from glassbox.data.raw import UNDOCUMENTED, read_checked
from glassbox.data.synthetic import generate_customers
from glassbox.validation import TableError

CONFIGS = Path(__file__).parents[2] / "configs"
CUSTOMERS = generate_customers(rows=2_000, seed=0)
WRITTEN = {name: written for written, name in NAMES.items()}
SECRET = 4_711_471_147  # Must never appear in a message

Change = Callable[[pd.DataFrame], pd.DataFrame]

DATA_FILE = Path(__file__).parents[2] / "configs/data.yaml"


def settings_for(file: Path, folder: Path) -> DataSettings:
    """The committed settings, with a source of this test in place of the usual ones."""
    source = DataSource(file=file, folder=folder, how_to_get="ask")
    return load_data_settings(DATA_FILE).model_copy(update={"sources": {"test": source}})


def to_csv(table: pd.DataFrame) -> bytes:
    return table.rename(columns=WRITTEN).to_csv(index=False).encode()


def problems_of(content: bytes) -> list[str]:
    with pytest.raises(TableError) as error:
        read_checked(content, "file.csv")
    assert error.value.__suppress_context__ or error.value.__context__ is None
    assert str(SECRET) not in str(error.value)
    return error.value.problems


def set_value(column: str, *values: object) -> Change:
    def change(table: pd.DataFrame) -> pd.DataFrame:
        cells = table[column].tolist()
        cells[10 : 10 + len(values)] = values
        return table.assign(**{column: pd.Series(cells, dtype="object")})

    return change


def test_synthetic_file_passes_and_comes_back_unchanged() -> None:
    pd.testing.assert_frame_equal(read_checked(to_csv(CUSTOMERS), "file.csv"), CUSTOMERS)


def test_order_of_the_columns_and_a_decimal_point_do_not_matter() -> None:
    other = CUSTOMERS[CUSTOMERS.columns[::-1]].astype({"LIMIT_BAL": "float64"})

    pd.testing.assert_frame_equal(read_checked(to_csv(other), "file.csv"), CUSTOMERS)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (set_value(ID, SECRET, SECRET), "ID: must not occur twice (2 rows)"),
        (set_value(ID, 0), "ID: must be 1 or more (1 rows)"),
        (set_value("LIMIT_BAL", 0), "LIMIT_BAL: must be from 1 to 10000000 (1 rows)"),
        (set_value("SEX", SECRET, 0), "SEX: must be 1 or 2 (2 rows)"),
        (set_value("EDUCATION", 7), "EDUCATION: must be from 0 to 6 (1 rows)"),
        (set_value("MARRIAGE", 4), "MARRIAGE: must be from 0 to 3 (1 rows)"),
        (set_value("AGE", 17), "AGE: must be from 18 to 120 (1 rows)"),
        (set_value("PAY_0", SECRET, -3, 10), "PAY_0: must be from -2 to 9 (3 rows)"),
        (
            set_value("BILL_AMT3", SECRET),
            "BILL_AMT3: must be from -10000000 to 10000000 (1 rows)",
        ),
        (set_value("PAY_AMT6", -1), "PAY_AMT6: must be from 0 to 10000000 (1 rows)"),
        (set_value(LABEL, 2), f"{LABEL}: must be 0 or 1 (1 rows)"),
        (
            set_value("AGE", f"about {SECRET}", None, 30.5, "inf"),
            "AGE: must be a whole number in every row (4 rows)",
        ),
        (lambda table: table.drop(columns=["AGE", LABEL]), "missing columns: X5, Y"),
        (
            lambda table: table.assign(**{str(SECRET): 1}),
            "unknown columns, counted from the left: 26",
        ),
        (lambda table: table.head(0), "no rows"),
    ],
)
def test_each_broken_rule_is_named_with_its_row_count(change: Change, problem: str) -> None:
    assert problems_of(to_csv(change(CUSTOMERS))) == [problem]


def test_every_broken_rule_is_reported_at_once() -> None:
    broken = set_value("AGE", 5)(set_value("SEX", 9, 9)(CUSTOMERS))

    assert len(problems_of(to_csv(broken))) == 2


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"\xff\xfe" + str(SECRET).encode(),
        to_csv(CUSTOMERS.head(3)) + b"1,2,3" * 20 + str(SECRET).encode(),
    ],
    ids=["empty", "not text", "a row that is too long"],
)
def test_file_that_is_no_table_is_refused(content: bytes) -> None:
    assert problems_of(content)


def test_file_without_a_header_does_not_put_its_first_row_into_the_message() -> None:
    rows = to_csv(set_value("BILL_AMT1", SECRET)(CUSTOMERS).iloc[10:20])

    assert "X23" in problems_of(rows.split(b"\n", 1)[1])[0]


@pytest.fixture
def settings(tmp_path: Path) -> DataSettings:
    file = tmp_path / "raw.csv"
    file.write_bytes(to_csv(CUSTOMERS))
    return settings_for(file, tmp_path / "out")


def test_lineage_identifies_the_file_and_counts_unexplained_codes(settings: DataSettings) -> None:
    source = settings.sources["test"]
    returned = prepare(settings, "test").lineage

    written = json.loads((source.folder / "interim/lineage.json").read_text(encoding="utf-8"))
    assert written == returned
    assert written["sha256"] == hashlib.sha256(source.file.read_bytes()).hexdigest()
    assert written["rows"] == len(CUSTOMERS)
    codes = written["undocumented_codes"]
    assert codes.keys() == UNDOCUMENTED.keys()
    assert codes["PAY_0"]["-2"] == (CUSTOMERS["PAY_0"] == -2).sum() > 0


def test_another_file_than_the_recorded_one_is_refused(settings: DataSettings) -> None:
    source = settings.sources["test"]

    def expecting(sha256: str) -> DataSettings:
        sources = {"test": source.model_copy(update={"sha256": sha256})}
        return settings.model_copy(update={"sources": sources})

    prepare(expecting(hashlib.sha256(source.file.read_bytes()).hexdigest()), "test")

    with pytest.raises(TableError, match="not the file this project was built on"):
        prepare(expecting("0" * 64), "test")


def test_real_source_has_a_hash_and_shares_no_folder_with_the_synthetic_one() -> None:
    sources = load_data_settings(CONFIGS / "data.yaml").sources

    assert sources["real"].sha256
    assert sources["real"].folder != sources["synthetic"].folder


def test_command_says_what_to_do_without_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    missing = CliRunner().invoke(app, ["data", "prepare", "--configs", str(CONFIGS)])
    unknown = CliRunner().invoke(
        app, ["data", "prepare", "--configs", str(CONFIGS), "--source", "other"]
    )

    assert (missing.exit_code, unknown.exit_code) == (1, 1)
    assert "data/README.md shows how to download it" in missing.output
    assert "Choose one of real, synthetic" in unknown.output


def test_command_prints_counts_and_no_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    file = tmp_path / "data/synthetic/credit_card_clients.csv"
    file.parent.mkdir(parents=True)
    arguments = ["data", "prepare", "--configs", str(CONFIGS), "--source", "synthetic"]

    file.write_bytes(to_csv(CUSTOMERS))
    passed = CliRunner().invoke(app, arguments)
    file.write_bytes(to_csv(set_value(BILLS[0], SECRET)(CUSTOMERS)))
    failed = CliRunner().invoke(app, arguments)

    assert passed.exit_code == 0, passed.output
    assert "Checked 2000 rows of the synthetic file" in passed.output
    assert failed.exit_code == 1
    assert "BILL_AMT1: must be from" in failed.output
    assert str(SECRET) not in failed.output
