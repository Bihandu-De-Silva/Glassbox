# Data

Nothing in this folder is committed apart from this file. A Git hook also blocks CSV and Parquet files everywhere except `tests/fixtures/`.

| Folder | Content |
|---|---|
| `raw/` | Files downloaded from Kaggle, unchanged. Empty until question Q6 is decided |
| `interim/` | Cleaned data |
| `vault/` | Gender and age, for fairness audits only |
| `splits/` | Fixed lists of IDs per split |
| `synthetic/` | Invented applications from `glassbox data synth` |
| `demo/` | Key, model and database of `glassbox demo`; safe to delete |

`uv run glassbox data synth` writes 10,000 invented applications to `synthetic/application_train.csv`. They have the column names and quirks of the real file but are not fitted to it, so results on them say nothing about real performance.

## The real data

The source is [Home Credit Default Risk](https://www.kaggle.com/competitions/home-credit-default-risk/data). **Do not download it yet.** The competition's rules limit the data to the purposes of the competition, and whether this project may use it is open. See Q1 and Q6 in [section 20.2 of the spec](../docs/PROJECT_SPEC.md#202-open-questions).

Once Q6 is decided in favour of this data:

1. Sign in to Kaggle, read the [rules](https://www.kaggle.com/competitions/home-credit-default-risk/rules) and accept them yourself. Kaggle offers the files only after that.
2. On the [data page](https://www.kaggle.com/competitions/home-credit-default-risk/data), download these four files one by one. The browser is enough, so no API token is needed.
   - `application_train.csv`
   - `bureau.csv`
   - `previous_application.csv`
   - `installments_payments.csv`
3. Unpack any file that arrives as a ZIP, and put the four CSV files into `data/raw/` without opening and saving them in a spreadsheet, which would change them.
4. Run `git status`. It must not list any of them.

`application_test.csv` has no labels and is not used.

Never share the files, or anything computed from them. Git ignores this folder, and the commit hook refuses CSV and Parquet files even after `git add -f`. The hook works only in a clone where `make setup` or `uv run pre-commit install` has run.
