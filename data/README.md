# Data

Nothing in this folder is committed apart from this file. A Git hook also blocks CSV and Parquet files everywhere except `tests/fixtures/`.

| Folder | Content |
|---|---|
| `raw/` | Files downloaded from Kaggle, unchanged |
| `interim/` | Cleaned data |
| `vault/` | Gender and age, for fairness audits only |
| `splits/` | Fixed lists of IDs per split |

The source is [Home Credit Default Risk](https://www.kaggle.com/competitions/home-credit-default-risk/data). Its competition terms apply, so do not share the files. The pipeline that reads them arrives with milestone M2.
