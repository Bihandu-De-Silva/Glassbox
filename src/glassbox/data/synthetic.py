"""Fake applications with the column names and quirks of Home Credit Default Risk.

The project now uses another dataset (ADR-017), and this file moves to its columns later.
Every number below is an assumption made from the public description of the columns. None is
fitted to real rows, so results on this data say nothing about real performance.
"""

from pathlib import Path

import numpy as np
import pandas as pd

DAYS_PER_YEAR = 365.25
NO_EMPLOYMENT_RECORD = 365_243  # How the source data marks it in DAYS_EMPLOYED

# Set by hand so that about 8% of the applicants have payment difficulties
_INTERCEPT = -2.3


def generate_applications(rows: int, seed: int) -> pd.DataFrame:
    """Return `rows` fake applications. The same arguments give the same table."""
    rng = np.random.default_rng(seed)

    # Gender has no effect on any other column, so the data holds no planted gender disparity.
    gender = rng.choice(["F", "M", "XNA"], size=rows, p=[0.6, 0.395, 0.005])
    age = rng.uniform(21, 69, rows)
    # Mostly pensioners have no employment record, which makes the marker a proxy for age.
    no_record = rng.random(rows) < np.where(age > 60, 0.8, 0.05)
    years_employed = np.minimum(rng.exponential(7, rows), age - 18)

    revolving = rng.random(rows) < 0.1
    income = rng.lognormal(np.log(150_000), 0.5, rows).round()
    goods_price = (income * rng.lognormal(np.log(2.5), 0.6, rows)).round()
    credit = (goods_price * rng.uniform(1, 1.4, rows)).round()
    annuity = (credit * rng.uniform(0.03, 0.09, rows)).round()

    # The direction of each effect matches `monotone` in configs/features.yaml.
    log_odds = (
        _INTERCEPT
        + 0.6 * np.log(credit / income)
        + 0.5 * np.log(annuity / income)
        + 2.5 * (credit / goods_price - 1)
        - 0.12 * np.where(no_record, 7, years_employed)
        - 0.3 * revolving
    )
    # The draw is the noise: a risky applicant often repays, and a safe one sometimes does not.
    target = rng.random(rows) < 1 / (1 + np.exp(-log_odds))

    return pd.DataFrame(
        {
            "TARGET": target.astype("int64"),
            "NAME_CONTRACT_TYPE": np.where(revolving, "Revolving loans", "Cash loans"),
            "CODE_GENDER": gender,
            "AMT_INCOME_TOTAL": income,
            "AMT_CREDIT": credit,
            "AMT_ANNUITY": np.where(rng.random(rows) < 0.01, np.nan, annuity),
            # A revolving loan often pays for nothing in particular.
            "AMT_GOODS_PRICE": np.where(
                rng.random(rows) < np.where(revolving, 0.2, 0.01), np.nan, goods_price
            ),
            # Days count backwards from the application.
            "DAYS_BIRTH": -(age * DAYS_PER_YEAR).astype("int64"),
            "DAYS_EMPLOYED": np.where(
                no_record,
                NO_EMPLOYMENT_RECORD,
                -(years_employed * DAYS_PER_YEAR).astype("int64"),
            ),
        }
    )


def write_applications(applications: pd.DataFrame, path: Path) -> None:
    """Write a CSV file like the real one, and create its folder if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Without a fixed line ending, Windows would write a different file for the same seed.
    applications.to_csv(path, index=False, lineterminator="\n")
