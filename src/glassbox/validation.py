"""Check a table against a schema without repeating what is in it.

Pandera puts the values that failed into its errors. They describe people, so only the column, the
rule and the number of rows leave this module.
"""

import pandas as pd
import pandera.pandas as pa


class TableError(ValueError):
    """A table breaks its rules. The message holds no value, no row and no ID."""

    def __init__(self, place: str, problems: list[str]) -> None:
        super().__init__("\n".join(f"{place}: {problem}" for problem in problems))
        self.problems = problems


def check_table(table: pd.DataFrame, schema: pa.DataFrameSchema, place: str) -> None:
    """Raise one error that lists every broken rule. `place` is what the message names."""
    try:
        schema.validate(table, lazy=True)
    except pa.errors.SchemaErrors as error:
        failures = error.failure_cases
    else:
        return
    counts = failures.groupby(["column", "check"], sort=False).size()
    problems = [f"{column}: {rule} ({count} rows)" for (column, rule), count in counts.items()]
    raise TableError(place, problems)
