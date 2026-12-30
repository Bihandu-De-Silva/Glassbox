"""Each quirk is counted and none is changed."""

import json
from pathlib import Path

import pandas as pd
import pytest

from glassbox.config import DataSettings, DataSource, load_data_settings
from glassbox.data.clean import SAME_AS, clean
from glassbox.data.columns import BILLS, ID, LABEL, PAYMENTS, STATUS
from glassbox.data.prepare import prepare
from glassbox.data.synthetic import generate_customers, write_customers

# A customer without any quirk
USUAL = {
    "LIMIT_BAL": 50_000,
    "SEX": 1,
    "EDUCATION": 1,
    "MARRIAGE": 1,
    "AGE": 40,
    **dict.fromkeys(STATUS, -1),
    **dict.fromkeys(BILLS, 1_000),
    **dict.fromkeys(PAYMENTS, 1_000),
    LABEL: 0,
}

DATA_FILE = Path(__file__).parents[2] / "configs/data.yaml"


def settings_for(file: Path, folder: Path) -> DataSettings:
    """The committed settings, with a source of this test in place of the usual ones."""
    source = DataSource(file=file, folder=folder, how_to_get="ask")
    return load_data_settings(DATA_FILE).model_copy(update={"sources": {"test": source}})


def customers(*changes: dict[str, int]) -> pd.DataFrame:
    """One customer per change. The payment of April makes each one different."""
    rows = [{**USUAL, "PAY_AMT6": n, **change} for n, change in enumerate(changes)]
    table = pd.DataFrame(rows)
    table.insert(0, ID, range(1, len(rows) + 1))
    return table


@pytest.mark.parametrize(
    ("rule", "quirks", "similar"),
    [
        (
            "undocumented_education",
            [{"EDUCATION": 0}, {"EDUCATION": 5}, {"EDUCATION": 6}],
            [{"EDUCATION": 4}, {"MARRIAGE": 3}],
        ),
        ("undocumented_marriage", [{"MARRIAGE": 0}], [{"MARRIAGE": 3}]),
        (
            "unexplained_repayment_status",
            [{"PAY_0": -2}, {"PAY_6": 0}, {"PAY_2": 0, "PAY_3": -2}],
            [{"PAY_0": 1}, {"PAY_0": 2}, {"PAY_AMT1": 0}],
        ),
        ("negative_bill", [{"BILL_AMT6": -1}], [{"BILL_AMT6": 0}]),
        (
            "bill_above_limit",
            [{"BILL_AMT1": 50_001}, {"BILL_AMT5": 1_700_000}],
            [{"BILL_AMT1": 50_000}, {"PAY_AMT1": 1_700_000}],
        ),
        (
            "repeats_an_earlier_row",
            [{"PAY_AMT6": 99}, {"PAY_AMT6": 99}],
            [{"PAY_AMT6": 98}, {"PAY_AMT6": 98, "AGE": 41}],
        ),
    ],
)
def test_quirk_is_counted_and_every_value_stays(
    rule: str, quirks: list[dict[str, int]], similar: list[dict[str, int]]
) -> None:
    table = customers(USUAL | {"PAY_AMT6": 7}, *({"PAY_AMT6": n} | q for n, q in enumerate(quirks)))
    looks_alike = customers(*({"PAY_AMT6": 10 + n} | s for n, s in enumerate(similar)))

    cleaned, report = clean(table)
    _, none = clean(looks_alike)

    # Of two equal rows, the first one repeats nothing.
    expected = len(quirks) - 1 if rule == "repeats_an_earlier_row" else len(quirks)
    assert {name: count for name, count in report.items() if count} == {rule: expected}
    assert set(none.values()) == {0}
    pd.testing.assert_frame_equal(cleaned.drop(columns=SAME_AS), table)


def test_equal_rows_are_marked_with_the_lowest_id() -> None:
    table = customers(*({"PAY_AMT6": amount} for amount in (5, 6, 5, 7, 5)))

    cleaned, _ = clean(table)

    assert cleaned[SAME_AS].tolist() == [1, 2, 1, 4, 1]


def test_preparing_twice_gives_the_same_files(tmp_path: Path) -> None:
    file = tmp_path / "raw.csv"
    write_customers(generate_customers(rows=2_000, seed=0), file)
    contents = []
    for name in ("first", "second", "second"):  # Also into a folder that already has files
        prepared = prepare(settings_for(file, tmp_path / name), "test")
        interim = tmp_path / name / "interim"
        contents.append({path.name: path.read_bytes() for path in interim.iterdir()})

    assert contents[0] == contents[1] == contents[2]
    assert json.loads(contents[0]["cleaning.json"]) == prepared.cleaning
    assert len(pd.read_parquet(interim / "customers.parquet")) == 2_000
