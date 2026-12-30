"""One explicit rule per quirk of the raw file: spec section 5.3.

No rule changes a value, because no quirk is certainly an error. Each is counted, so that the data
card can state it, and a later choice, such as winsorising, stays visible in the code that makes it.
"""

import pandas as pd

from glassbox.data.columns import BILLS, ID, STATUS
from glassbox.data.raw import UNDOCUMENTED

# Added by cleaning: the lowest ID among rows that are equal in everything else. Such rows must
# not end up in different splits.
SAME_AS = "SAME_AS"


def clean(table: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """Return the table with `SAME_AS` added, and the number of rows that each rule concerns."""
    others = [name for name in table.columns if name != ID]
    same_as = table.groupby(others, sort=False)[ID].transform("min")
    bills = table[list(BILLS)]
    report = {
        "undocumented_education": _count(table["EDUCATION"].isin(UNDOCUMENTED["EDUCATION"])),
        "undocumented_marriage": _count(table["MARRIAGE"].isin(UNDOCUMENTED["MARRIAGE"])),
        "unexplained_repayment_status": _count(
            table[list(STATUS)].isin(UNDOCUMENTED[STATUS[0]]).any(axis="columns")
        ),
        "negative_bill": _count((bills < 0).any(axis="columns")),
        "bill_above_limit": _count(bills.gt(table["LIMIT_BAL"], axis="index").any(axis="columns")),
        "repeats_an_earlier_row": _count(same_as != table[ID]),
    }
    return table.assign(**{SAME_AS: same_as}), report


def _count(rows: pd.Series) -> int:
    return int(rows.sum())
