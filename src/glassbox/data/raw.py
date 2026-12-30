"""Read a raw file, in the format of UCI's CSV export."""

from collections.abc import Collection
from io import BytesIO

import pandas as pd

from glassbox.data.columns import NAMES


def read_columns(content: bytes, columns: Collection[str]) -> pd.DataFrame:
    """Return only these columns, under the names of `columns.py`. The others are never loaded."""
    wanted = [written for written, name in NAMES.items() if name in columns]
    return pd.read_csv(BytesIO(content), usecols=wanted).rename(columns=NAMES)
