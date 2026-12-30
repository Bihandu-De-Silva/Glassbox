"""Read a raw file, in the format of UCI's CSV export, and check it: spec section 5.6."""

import warnings
from collections.abc import Collection
from io import BytesIO

import numpy as np
import pandas as pd
import pandera.pandas as pa

from glassbox.data.columns import BILLS, ID, LABEL, NAMES, PAYMENTS, STATUS
from glassbox.validation import TableError, check_table

# Far above the largest amounts of the source, which are below 2 million
_LARGEST_AMOUNT = 10_000_000

# Codes that occur in the file although the source does not explain them: spec section 5.3
UNDOCUMENTED = {"EDUCATION": (0, 5, 6), "MARRIAGE": (0,), **{name: (-2, 0) for name in STATUS}}


def _between(low: int, high: int) -> pa.Check:
    return pa.Check.in_range(low, high, error=f"must be from {low} to {high}")


# Every value of the file is a whole number, codes included.
RAW_SCHEMA = pa.DataFrameSchema(
    {
        ID: pa.Column(
            "int64",
            [
                pa.Check.ge(1, error="must be 1 or more"),
                pa.Check(lambda ids: ~ids.duplicated(keep=False), error="must not occur twice"),
            ],
        ),
        "LIMIT_BAL": pa.Column("int64", _between(1, _LARGEST_AMOUNT)),
        "SEX": pa.Column("int64", pa.Check.isin([1, 2], error="must be 1 or 2")),
        "EDUCATION": pa.Column("int64", _between(0, 6)),
        "MARRIAGE": pa.Column("int64", _between(0, 3)),
        "AGE": pa.Column("int64", _between(18, 120)),
        **{name: pa.Column("int64", _between(-2, 9)) for name in STATUS},
        **{name: pa.Column("int64", _between(-_LARGEST_AMOUNT, _LARGEST_AMOUNT)) for name in BILLS},
        **{name: pa.Column("int64", _between(0, _LARGEST_AMOUNT)) for name in PAYMENTS},
        LABEL: pa.Column("int64", pa.Check.isin([0, 1], error="must be 0 or 1")),
    },
    strict=True,
    ordered=True,
)


def read_columns(content: bytes, columns: Collection[str]) -> pd.DataFrame:
    """Return only these columns, under the names of `columns.py`. The others are never loaded."""
    wanted = [written for written, name in NAMES.items() if name in columns]
    return pd.read_csv(BytesIO(content), usecols=wanted).rename(columns=NAMES)


def read_checked(content: bytes, place: str) -> pd.DataFrame:
    """Return the whole table under the names of `columns.py`, or an error that lists each problem.

    The columns come first, then the types, then the values, because each step needs the one
    before. `place` is what an error message names.
    """
    table = _parse(content, place)
    problems = []
    if missing := [written for written in NAMES if written not in table.columns]:
        problems.append(f"missing columns: {', '.join(missing)}")
    if unknown := [n for n, name in enumerate(table.columns, start=1) if name not in NAMES]:
        # By position, because in a file without a header the first row takes the place of names.
        positions = ", ".join(map(str, unknown))
        problems.append(f"unknown columns, counted from the left: {positions}")
    if problems:
        raise TableError(place, problems)
    if table.empty:
        raise TableError(place, ["no rows"])

    table = table[list(NAMES)].rename(columns=NAMES)
    for name in table.columns:
        numbers = pd.to_numeric(table[name], errors="coerce").replace([np.inf, -np.inf], np.nan)
        if wrong := int((numbers.isna() | (numbers % 1 != 0)).sum()):
            problems.append(f"{name}: must be a whole number in every row ({wrong} rows)")
        else:
            table[name] = numbers.astype("int64")
    if problems:
        raise TableError(place, problems)
    check_table(table, RAW_SCHEMA, place)
    return table


def _parse(content: bytes, place: str) -> pd.DataFrame:
    try:
        with warnings.catch_warnings():
            # Otherwise a row that is too long is cut with only a warning.
            warnings.simplefilter("error", pd.errors.ParserWarning)
            # Without a guess, pandas would take the first column for row labels in such a file.
            return pd.read_csv(BytesIO(content), index_col=False)
    except (ValueError, pd.errors.ParserWarning):
        # Without the original error, which can repeat a part of the file
        raise TableError(place, ["not a CSV file with one value per column"]) from None


def count_undocumented(table: pd.DataFrame) -> dict[str, dict[str, int]]:
    """Count each code that the source does not explain."""
    return {
        name: {str(code): int((table[name] == code).sum()) for code in codes}
        for name, codes in UNDOCUMENTED.items()
    }
