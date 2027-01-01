"""Invented card customers with the columns and quirks of Default of Credit Card Clients.

Every number below is an assumption made from the public description of the columns. None is
fitted to real rows, so results on this data say nothing about real performance.
"""

from pathlib import Path

import numpy as np
import pandas as pd

from glassbox.data.columns import BILLS, ID, LABEL, NAMES, PAYMENTS, STATUS

MONTHS = 6
PLANTED = "planted_bias"  # Has to be in the path of every file that holds a planted disparity
PLANTED_AGAINST = 2  # The code of `SEX`. The choice is arbitrary and says nothing about anybody.

# Set by hand so that about 22% of the customers default
_INTERCEPT = -2.2


def generate_customers(rows: int, seed: int, bias_strength: float = 0) -> pd.DataFrame:
    """Return `rows` invented customers. The same arguments give the same table.

    `bias_strength` is the share of the people who repaid, in one group, whose history looks worse
    than it is. Zero plants nothing.
    """
    if not 0 <= bias_strength <= 1:
        raise ValueError("bias_strength must be from 0 to 1")
    rng = np.random.default_rng(seed)

    # Nobody's gender, age, education or marital status affects any other column, so the data
    # holds no planted disparity. The codes 0, 5 and 6 exist in the source without an explanation.
    sex = rng.choice([1, 2], size=rows, p=[0.4, 0.6])
    age = np.clip(21 + rng.gamma(2.2, 6.5, rows), 21, 79).astype("int64")
    education = rng.choice(range(7), size=rows, p=[0.001, 0.35, 0.46, 0.165, 0.004, 0.015, 0.005])
    marriage = rng.choice(range(4), size=rows, p=[0.004, 0.45, 0.535, 0.011])

    limit = np.clip(rng.lognormal(np.log(140_000), 0.8, rows), 10_000, 1_000_000)
    limit = (limit / 10_000).round() * 10_000
    strain = rng.normal(size=rows)  # What makes somebody use more, pay less and pay late
    pays_in_full = rng.random(rows) < 1 / (1 + np.exp(1 + strain))
    unused = rng.random(rows) < 0.08
    use = 1 / (1 + np.exp(0.8 - 0.9 * strain - rng.normal(size=rows)))
    use = np.where(pays_in_full, 0.3 * use, 1.1 * use) * ~unused

    bills, payments = np.zeros((MONTHS, rows)), np.zeros((MONTHS, rows))
    status = np.zeros((MONTHS, rows), dtype="int64")
    owed = use * limit  # The bill of March, which the data does not show
    late = np.zeros(rows, dtype="int64")
    for month in reversed(range(MONTHS)):  # Column 0 is September, and April comes first.
        # Somebody who is behind often stays behind.
        behind = late > 0
        missed = rng.random(rows) < 1 / (1 + np.exp(2.9 - 1.1 * strain - 1.8 * behind))
        missed &= owed > 0
        late = np.where(missed, np.minimum(late + 1, 8), 0)
        share = np.where(pays_in_full, 1, rng.beta(1.2, 9, rows)) * ~missed
        payments[month] = (share * np.maximum(owed, 0)).round()
        spending = rng.lognormal(-2.2, 0.8, rows) * use * limit
        drift = np.where(pays_in_full, use * limit, owed - payments[month] + spending)
        refund = rng.random(rows) < 0.01  # Leaves a credit balance
        owed = np.where(refund, -0.02 * limit * rng.random(rows), drift).round()
        bills[month] = owed
        nothing_to_pay = unused | ((payments[month] == 0) & ~missed)
        on_time = np.where(nothing_to_pay, -2, np.where(pays_in_full, -1, 0))
        status[month] = np.where(missed, late, on_time)

    paid = payments[0] + payments[1]
    due = np.maximum(bills[1], 0) + np.maximum(bills[2], 0)
    paid_share = np.where(due > 0, np.minimum(paid / np.maximum(due, 1), 1), 1)
    # The direction of each effect matches `monotone` in configs/features.yaml.
    log_odds = (
        _INTERCEPT
        + 0.8 * np.minimum(np.maximum(status[0], 0), 3)
        + 0.4 * np.minimum(np.maximum(status[1], 0), 3)
        + 0.25 * (status > 0).sum(axis=0)
        + 1.6 * bills[0] / limit
        - 0.6 * paid_share
    )
    # The draw is the noise: a risky customer often pays, and a safe one sometimes does not.
    label = rng.random(rows) < 1 / (1 + np.exp(-log_odds))

    customers = pd.DataFrame(
        {
            "LIMIT_BAL": limit,
            "SEX": sex,
            "EDUCATION": education,
            "MARRIAGE": marriage,
            "AGE": age,
            **dict(zip(STATUS, status, strict=True)),
            **dict(zip(BILLS, bills, strict=True)),
            **dict(zip(PAYMENTS, payments, strict=True)),
            LABEL: label,
        }
    ).astype("int64")
    if bias_strength > 0:
        _plant_bias(customers, bias_strength, seed)
    # A few rows repeat an earlier one in everything but the ID.
    repeated = rows // 1_000
    customers.iloc[rows - repeated :] = customers.iloc[:repeated].to_numpy()
    customers.insert(0, ID, np.arange(1, rows + 1))
    return customers


def _plant_bias(customers: pd.DataFrame, strength: float, seed: int) -> None:
    """Give some people of one group who repaid the account history of somebody who did not.

    The outcome stays, so the group repays as well as before and only looks worse. Each history
    is a real one of the table, so nothing in a row shows that it was moved. A model learns to
    refuse such histories and never sees whose they are.
    """
    # Numbers of its own, so that everything else stays as it is without a planted bias
    rng = np.random.default_rng([seed, 1])
    group, defaulted = customers["SEX"] == PLANTED_AGAINST, customers[LABEL] == 1
    chosen = group & ~defaulted & (rng.random(len(customers)) < strength)
    givers = np.flatnonzero(~group & defaulted)
    if len(givers) == 0:
        raise ValueError("a planted bias needs more customers")
    history = ["LIMIT_BAL", *STATUS, *BILLS, *PAYMENTS]
    taken = customers[history].iloc[rng.choice(givers, int(chosen.sum()))]
    customers.loc[chosen, history] = taken.to_numpy()


def write_customers(customers: pd.DataFrame, path: Path) -> None:
    """Write a CSV file like the real one, and create its folder if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    in_file = customers.rename(columns={name: written for written, name in NAMES.items()})
    # Without a fixed line ending, Windows would write a different file for the same seed.
    in_file.to_csv(path, index=False, lineterminator="\n")
