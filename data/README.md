# Data

Nothing in this folder is committed apart from this file. A Git hook also blocks CSV and Parquet files everywhere except `tests/fixtures/`.

| Folder | Content |
|---|---|
| `raw/` | The file downloaded from UCI, unchanged |
| `interim/` | Cleaned data |
| `vault/` | Gender and age, for fairness audits only |
| `splits/` | Fixed lists of IDs per split |
| `synthetic/` | Invented customers from `glassbox data synth` |
| `planted_bias/` | Invented customers with a disparity planted on purpose, to test the fairness gate |
| `demo/` | Key, model and database of `glassbox demo`; safe to delete |

`uv run glassbox data synth` writes 10,000 invented card customers to `synthetic/credit_card_clients.csv`, in the format of the real file below. They are not fitted to any real data, so results on them say nothing about real performance.

## The real data

The source is [Default of Credit Card Clients](https://archive.ics.uci.edu/dataset/350/default+of+credit+card+clients) from the UCI Machine Learning Repository. [Section 5 of the spec](../docs/PROJECT_SPEC.md#5-data) describes its columns, limits and quirks, and [ADR-017](../docs/adr/017-default-of-credit-card-clients.md) explains why it was chosen.

**Licence:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Anything published from it must name the source:

> Yeh, I. (2009). Default of Credit Card Clients [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C55S3H

### Download

No account is needed. Run this in the repository folder.

**macOS, Linux or WSL2**

```bash
mkdir -p data/raw
curl -fL -o data/raw/credit_card_clients.csv https://archive.ics.uci.edu/static/public/350/data.csv
sha256sum data/raw/credit_card_clients.csv    # on macOS: shasum -a 256
```

**Windows PowerShell**

```powershell
New-Item -ItemType Directory -Force data\raw
curl.exe -fL -o data\raw\credit_card_clients.csv https://archive.ics.uci.edu/static/public/350/data.csv
Get-FileHash data\raw\credit_card_clients.csv
```

The file has 2,897,080 bytes, 30,000 rows and 25 columns. On 27 December 2026 its SHA-256 was:

```text
45bcf4df62ff2e237a74eb155cabfb4bbbc171219a0637daef44fdad07503dd0
```

Another hash means that UCI changed the file. Find out what changed before using it.

This is UCI's CSV export, with the column names `X1` to `X23` and `Y`. It holds the same values as the original Excel workbook, so nothing here needs to read Excel files.

### Check it

```bash
uv run glassbox data prepare
```

`make data` does the same. This compares the hash, checks every column against its rules, counts the quirks, moves gender and age to `vault/`, writes the rest to `interim/`, and creates the splits. It prints counts and never a row. `--source synthetic` does it with the file from `glassbox data synth`, in `synthetic/`.

Existing splits are never replaced. If the command stops because of them, the file or the settings have changed, and results on new splits cannot be compared with earlier ones. The [data card](../docs/data_card.md) describes the result.

### Keep it out of Git

The licence would allow sharing the file, but it describes real people, so no row enters the repository. Git ignores this folder, and the commit hook refuses CSV and Parquet files even after `git add -f`. The hook works only in a clone where `make setup` or `uv run pre-commit install` has run.
