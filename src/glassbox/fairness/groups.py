"""Put customers into groups by gender and age: spec section 9.2."""

from pathlib import Path

import numpy as np
import pandas as pd

from glassbox.data.audit_vault import add_protected
from glassbox.data.columns import ID
from glassbox.domain import Attribute

GENDERS = {1: "men", 2: "women"}  # As recorded in `SEX`. Every row has one of the two.
AGES = {0: "under 30", 30: "30 to 44", 45: "45 and over"}  # Named by the lowest age in it
OLDEST = 60  # Too few to measure alone, so they are counted and belong to the last band.


def open_groups(customers: pd.Index, vault: Path, reason: str) -> pd.DataFrame:
    """Read gender and age of these customers. The vault logs the reason."""
    table = add_protected(pd.DataFrame({ID: customers}), vault, reason=reason).set_index(ID)
    return name_groups(table["SEX"], table["AGE"]).assign(oldest=table["AGE"] >= OLDEST)


def name_groups(sex: pd.Series, age: pd.Series) -> pd.DataFrame:
    """Return the group of each customer for every attribute."""
    if not sex.isin(list(GENDERS)).all():
        raise ValueError("SEX: a code that belongs to no group")
    if not (age >= 0).all():
        raise ValueError("AGE: every customer needs an age")
    gender = sex.map(GENDERS)
    lowest = np.array(list(AGES))
    names = np.array(list(AGES.values()))
    band = pd.Series(names[np.searchsorted(lowest, age, side="right") - 1], index=age.index)
    return pd.DataFrame(
        {
            Attribute.GENDER.value: gender,
            Attribute.AGE.value: band,
            Attribute.GENDER_AND_AGE.value: gender + " " + band,
        }
    )


def names_of(attribute: Attribute) -> tuple[str, ...]:
    """List every group, so that one without customers is not forgotten."""
    genders, ages = tuple(GENDERS.values()), tuple(AGES.values())
    match attribute:
        case Attribute.GENDER:
            return genders
        case Attribute.AGE:
            return ages
        case Attribute.GENDER_AND_AGE:
            return tuple(f"{gender} {age}" for gender in genders for age in ages)
