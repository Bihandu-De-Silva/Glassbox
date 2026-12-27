# Data

Nothing in this folder is committed apart from this file. A Git hook also blocks CSV and Parquet files everywhere except `tests/fixtures/`.

| Folder | Content |
|---|---|
| `raw/` | Files downloaded from Kaggle, unchanged |
| `interim/` | Cleaned data |
| `vault/` | Gender and age, for fairness audits only |
| `splits/` | Fixed lists of IDs per split |
| `synthetic/` | Invented applications from `glassbox data synth` |
| `demo/` | Key, model and database of `glassbox demo`; safe to delete |

`uv run glassbox data synth` writes 10,000 invented applications to `synthetic/application_train.csv`. They have the column names and quirks of the real file but are not fitted to it, so results on them say nothing about real performance.

The source of the real data is [Home Credit Default Risk](https://www.kaggle.com/competitions/home-credit-default-risk/data). Its competition terms apply, so do not share the files. The pipeline that reads them arrives with milestone M2.
