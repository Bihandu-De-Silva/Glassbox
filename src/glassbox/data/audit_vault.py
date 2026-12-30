"""The only door to the protected attributes, gender and age.

They exist to measure fairness and are never model inputs. `features`, `modeling.train` and
`api` must not import this module, directly or through another one. import-linter checks this.
"""

from pathlib import Path

import pandas as pd

from glassbox.data.columns import ID, PROTECTED
from glassbox.data.records import record_opening

_FILE = "protected.parquet"
_LOG = "openings.jsonl"


def move_to_vault(table: pd.DataFrame, vault: Path) -> pd.DataFrame:
    """Write the protected attributes to the vault, and return the table without them."""
    vault.mkdir(parents=True, exist_ok=True)
    table[[ID, *PROTECTED]].to_parquet(vault / _FILE, index=False)
    return table.drop(columns=list(PROTECTED))


def add_protected(table: pd.DataFrame, vault: Path, *, reason: str) -> pd.DataFrame:
    """Return the rows of the table with their gender and age, matched by ID.

    The reason goes into a log in the vault, with the number of rows. No attribute does.
    """
    record_opening(vault / _LOG, reason, rows=len(table))
    protected = pd.read_parquet(vault / _FILE)
    if unknown := int((~table[ID].isin(protected[ID])).sum()):
        raise ValueError(f"{unknown} rows have an ID that is not in the vault")
    return table.merge(protected, on=ID, how="left", validate="many_to_one")
