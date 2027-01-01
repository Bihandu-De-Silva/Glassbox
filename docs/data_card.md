# Data card: Default of Credit Card Clients

What the data is, how the project prepares it, and what it cannot support. [Section 5 of the specification](PROJECT_SPEC.md#5-data) has the reasons in full.

> **State on 30 December 2026.** `glassbox data prepare` has run on the real file with the hash below. The counts on this page match its report.

## Source

| | |
|---|---|
| **Name** | Default of Credit Card Clients |
| **Publisher** | UCI Machine Learning Repository, https://doi.org/10.24432/C55S3H |
| **Author** | Yeh, I. (2009) |
| **Licence** | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Results and a trained model may be published with credit to the source |
| **Content** | 30,000 credit card customers of one bank in Taiwan, one row each, 25 columns |
| **Period** | April to September 2005. The outcome is the payment of October 2005 |
| **Outcome** | 6,636 customers defaulted, 22.1% |
| **File** | `credit_card_clients.csv`, 2,897,080 bytes |
| **SHA-256** | `45bcf4df62ff2e237a74eb155cabfb4bbbc171219a0637daef44fdad07503dd0` |

`glassbox data prepare` refuses a file with another hash. The file is not in the repository, because it describes real people. [data/README.md](../data/README.md) shows how to download it.

## Intended use

- **For:** showing how a credit decision can be explained, challenged, audited and reproduced, and measuring what fairness rules cost on this data
- **Not for:** real lending, conclusions about applicants in Germany or the EU, or a statement about any person in the data

## Columns

[configs/features.yaml](../configs/features.yaml) gives every column a status and a reason. A column that is not listed cannot be used.

| Status | Columns | Where they go |
|---|---|---|
| **Allowed** (19) | `LIMIT_BAL`, six `PAY_*`, six `BILL_AMT*`, six `PAY_AMT*` | Feature builder. `LIMIT_BAL` is only the yardstick for the others ([ADR-018](adr/018-card-customer-asks-for-a-limit.md)) |
| **Audit only** (2) | `SEX`, `AGE` | The vault, for fairness audits. Each opening needs a reason and is logged |
| **Denied** (4) | `ID`, `EDUCATION`, `MARRIAGE`, the outcome | Working data, but the builder refuses them. The benchmark that measures the price of leaving education and marital status out reads them in M3 |

## Preparation

`make data` runs these steps. On Windows without `make`, it is `uv run glassbox data prepare`.

1. **Check.** The hash, the columns, the types and the range or codes of each column. An error names the column, the rule and the number of rows, never a value.
2. **Clean.** Each quirk is counted and none is changed, because none is certainly an error.
3. **Separate.** Gender and age move to `data/vault/`. The rest goes to `data/interim/`.
4. **Split.** Five lists of IDs in `data/splits/`, which are never replaced.
5. **Record.** `lineage.json` holds the hash, the size and the counts.
6. **Check the features.** Each one must be within the range of the registry.

### Quirks

| Quirk | Rows | Rule |
|---|---|---|
| Codes 0, 5 and 6 in `EDUCATION`, not documented | 345 | Kept. Not a model input |
| Code 0 in `MARRIAGE`, not documented | Fewer than 100 | Kept. Not a model input |
| Codes -2 and 0 in `PAY_*`, not explained | 25,939 have at least one | Kept as separate codes. **Assumption:** neither is a delay, so `months_late` is 0 |
| Negative bill | 1,930 | Kept. Probably a credit balance, but the source does not say so |
| Bill above the limit | 3,931 | Kept. Using more than 100% of a limit is possible |
| Rows that repeat another in everything but the ID | Fewer than 100 | Kept, and always in the same split |
| Extreme amounts, up to about 1.7 million | | Kept. Four ratios are cut at the 0.5% and 99.5% quantiles of the training rows when features are built |

No value is missing in the file.

The training split supports the assumption about -2 and 0 without proving it. In the latest month, 12.9% of the customers with -2 and 12.8% of those with 0 defaulted, against 16.6% with -1 (paid on time) and 34.1% with 1 (one month late).

### Features

Fifteen features come from the six months of an account, and [configs/features.yaml](../configs/features.yaml) gives each a reason, a range and a direction. They use April to September only. The outcome is the payment of October, so no feature can know it: the name of each source column fixes its month, and a test compares the list of columns that the features use with the columns of those six months.

A share of the bills that was paid is missing for an account without a bill. That is different from 0, which means that nothing was paid.

### Splits

The rows are divided at random with seed 0, with the same share of defaults in each split.

| Split | Share | Rows, about | Only used for |
|---|---|---|---|
| `train` | 60% | 18,000 | Fitting, and the limits for extreme values |
| `valid` | 10% | 3,000 | Early stopping and tuning |
| `calib` | 10% | 3,000 | Calibration |
| `policy` | 10% | 3,000 | Choosing thresholds, comparing mitigations |
| `test` | 10% | 3,000 | Final report. Each opening is logged with its reason |

## Limits

1. **It does not represent Germany or the EU.** The data comes from one bank in Taiwan. No conclusion about German applicants is valid.
2. **It is old and covers one moment.** It ends in October 2005. A true out-of-time test is impossible, and real drift cannot be shown.
3. **It describes customers, not applicants.** Outcomes exist only for people who already had a card. How people who were refused one would have repaid is unknown, and this affects the fairness results as well.
4. **It has no income, employment or loan term.** It cannot say whether somebody can afford a repayment.
5. **The credit limit is an earlier decision of the bank.** Customers with high limits default less: 13.8% in the highest fifth against 31.8% in the lowest. This does not show that a lower limit causes default. The data also cannot show what a much higher limit would do, so a person decides on such a request.
6. **Some codes are undocumented.** The assumption about -2 and 0 affects most rows and could be wrong.
7. **It has few older customers.** Only 339 people are 60 or over, too few for separate statistics.

The amounts are New Taiwan dollars of 2005. No feature is an amount of money, so none depends on the currency.

## Synthetic data

Tests, CI and the demo use invented customers from `glassbox data synth`. They have the same columns and quirks and go through the same steps, in a folder of their own. They are not fitted to the real rows, so results on them say nothing about real performance.
