# Fairness report

**The model does not treat all groups equally enough: of the customers who repaid, it would approve 66.5% of the men under 30 and 74.5% of the women 30 to 44, a gap of 8.0 points where 5 are allowed.**

This page shows how the model treats men and women, three age groups, and both together. It was measured on the 3,000 customers of the `policy` split, on which nothing was trained. `glassbox model report` writes it from [fairness.json](fairness.json). Change neither by hand.

## Result

**The gate refused the model.** It was not promoted, and the service does not accept it. The limits were written before this result was known, and stay ([ADR-020](adr/020-keep-the-model-and-the-limits.md) says why, and what else was tried).

| Check | Groups | Value | Limit | Result |
| --- | --- | --- | --- | --- |
| Gap in approval among those who repaid | men under 30 against women 30 to 44 | +0.080 (+0.012 to +0.153) | 0.05 | **Failed** |
| Predicted minus observed risk | 45 and over | -0.021 (-0.053 to +0.012) | ±0.02 | **Failed** |
| Predicted minus observed risk | men under 30 | +0.026 (-0.013 to +0.065) | ±0.02 | **Failed** |
| Predicted minus observed risk | women 45 and over | -0.031 (-0.075 to +0.014) | ±0.02 | **Failed** |
| Gap in approval among those who repaid | men against women | +0.023 (-0.014 to +0.062) | 0.05 | Passed with a warning |
| Gap in approval among those who repaid | under 30 against 30 to 44 | +0.047 (+0.002 to +0.087) | 0.05 | Passed with a warning |
| Predicted minus observed risk | men | +0.004 (-0.017 to +0.026) | ±0.02 | Passed with a warning |
| Predicted minus observed risk | women | +0.003 (-0.014 to +0.021) | ±0.02 | Passed with a warning |
| Predicted minus observed risk | under 30 | +0.013 (-0.009 to +0.037) | ±0.02 | Passed with a warning |
| Predicted minus observed risk | 30 to 44 | +0.006 (-0.013 to +0.024) | ±0.02 | Passed with a warning |
| Predicted minus observed risk | men 30 to 44 | -0.002 (-0.031 to +0.026) | ±0.02 | Passed with a warning |
| Predicted minus observed risk | men 45 and over | -0.010 (-0.054 to +0.035) | ±0.02 | Passed with a warning |
| Predicted minus observed risk | women under 30 | +0.006 (-0.024 to +0.037) | ±0.02 | Passed with a warning |
| Predicted minus observed risk | women 30 to 44 | +0.012 (-0.012 to +0.033) | ±0.02 | Passed with a warning |
| Ratio of approval rates | men against women | 0.931 (0.875 to 0.982) | warns below 0.80 | Passed |
| Ratio of approval rates | 45 and over against 30 to 44 | 0.926 (0.856 to 1.000) | warns below 0.80 | Passed |
| Ratio of approval rates | men under 30 against women 30 to 44 | 0.868 (0.771 to 0.958) | warns below 0.80 | Passed |

A value fails when it is beyond its limit. It passes with a warning when only its interval is. All intervals hold 95% of the values in resampled data, so they show what chance alone could change.

## Groups

![Share of the customers who repaid that each group gets approved](fairness_groups.svg)

Gender: from 70.2% (men) to 72.5% (women). Age: from 69.0% (under 30) to 73.7% (30 to 44). Gender and age together: from 66.5% (men under 30) to 74.5% (women 30 to 44). The tables hold every number of the chart.

"Approved" means that the predicted risk lies below break-even (0.182), before any person looks at the case.

### Gender

| Group | Customers | Approved among those who repaid | Predicted minus observed risk | Approved | Defaulted among approved | Sent to a person |
| --- | --- | --- | --- | --- | --- | --- |
| men | 1,185 | 70.2% (67.2% to 73.2%) | +0.4% (-1.7% to +2.6%) | 60.4% (57.6% to 63.2%) | 10.9% (8.7% to 13.2%) | 46.4% (43.7% to 49.3%) |
| women | 1,815 | 72.5% (70.1% to 74.7%) | +0.3% (-1.4% to +2.1%) | 64.9% (62.7% to 67.0%) | 12.1% (10.3% to 14.1%) | 41.7% (39.4% to 44.0%) |

| Largest difference | Highest | Lowest | Percentage points |
| --- | --- | --- | --- |
| Approved among those who repaid | women | men | 2.3 (-1.4 to 6.2) |
| Predicted minus observed risk | men | women | 0.1 (-2.7 to 2.7) |
| Approved | women | men | 4.5 (1.1 to 8.2) |
| Defaulted among approved | women | men | 1.2 (-1.7 to 4.1) |
| Sent to a person | men | women | 4.7 (1.4 to 8.6) |

The lowest approval rate, as a share of the highest one: 0.93 (0.88 to 0.98).

### Age

| Group | Customers | Approved among those who repaid | Predicted minus observed risk | Approved | Defaulted among approved | Sent to a person |
| --- | --- | --- | --- | --- | --- | --- |
| under 30 | 946 | 69.0% (65.7% to 72.3%) | +1.3% (-0.9% to +3.7%) | 61.5% (58.5% to 64.7%) | 12.4% (9.7% to 15.1%) | 44.8% (41.8% to 47.9%) |
| 30 to 44 | 1,530 | 73.7% (71.5% to 76.1%) | +0.6% (-1.3% to +2.4%) | 65.1% (62.8% to 67.5%) | 10.6% (8.8% to 12.8%) | 41.3% (38.9% to 43.9%) |
| 45 and over | 524 | 69.8% (65.1% to 74.1%) | -2.1% (-5.3% to +1.2%) | 60.3% (56.2% to 64.3%) | 13.6% (9.8% to 17.4%) | 47.9% (43.7% to 52.0%) |

| Largest difference | Highest | Lowest | Percentage points |
| --- | --- | --- | --- |
| Approved among those who repaid | 30 to 44 | under 30 | 4.7 (0.2 to 8.7) |
| Predicted minus observed risk | under 30 | 45 and over | 3.4 (-0.4 to 7.5) |
| Approved | 30 to 44 | 45 and over | 4.8 (-0.0 to 9.4) |
| Defaulted among approved | 45 and over | 30 to 44 | 3.0 (-1.1 to 7.2) |
| Sent to a person | 45 and over | 30 to 44 | 6.6 (1.8 to 11.0) |

The lowest approval rate, as a share of the highest one: 0.93 (0.86 to 1.00).

### Gender and age together

| Group | Customers | Approved among those who repaid | Predicted minus observed risk | Approved | Defaulted among approved | Sent to a person |
| --- | --- | --- | --- | --- | --- | --- |
| men under 30 | 319 | 66.5% (60.2% to 72.3%) | +2.6% (-1.3% to +6.5%) | 58.0% (52.0% to 63.2%) | 10.8% (6.5% to 15.3%) | 49.5% (44.3% to 55.3%) |
| men 30 to 44 | 615 | 72.6% (68.8% to 76.4%) | -0.2% (-3.1% to +2.6%) | 62.6% (58.9% to 66.1%) | 10.6% (7.7% to 14.0%) | 43.7% (40.1% to 47.5%) |
| men 45 and over | 251 | 69.0% (62.4% to 75.4%) | -1.0% (-5.4% to +3.5%) | 58.2% (52.1% to 64.6%) | 11.6% (6.5% to 16.6%) | 49.0% (42.8% to 55.2%) |
| women under 30 | 627 | 70.3% (66.3% to 74.2%) | +0.6% (-2.4% to +3.7%) | 63.3% (59.5% to 67.0%) | 13.1% (10.0% to 16.6%) | 42.4% (38.6% to 46.3%) |
| women 30 to 44 | 915 | 74.5% (71.4% to 77.6%) | +1.2% (-1.2% to +3.3%) | 66.8% (63.7% to 69.9%) | 10.6% (8.3% to 13.3%) | 39.7% (36.4% to 43.0%) |
| women 45 and over | 273 | 70.6% (63.9% to 76.4%) | -3.1% (-7.5% to +1.4%) | 62.3% (56.1% to 68.1%) | 15.3% (10.0% to 20.6%) | 46.9% (40.8% to 52.6%) |

| Largest difference | Highest | Lowest | Percentage points |
| --- | --- | --- | --- |
| Approved among those who repaid | women 30 to 44 | men under 30 | 8.0 (1.2 to 15.3) |
| Predicted minus observed risk | men under 30 | women 45 and over | 5.8 (0.0 to 11.5) |
| Approved | women 30 to 44 | men under 30 | 8.8 (2.7 to 15.5) |
| Defaulted among approved | women 45 and over | women 30 to 44 | 4.7 (-0.8 to 10.6) |
| Sent to a person | men under 30 | women 30 to 44 | 9.9 (4.0 to 16.4) |

The lowest approval rate, as a share of the highest one: 0.87 (0.77 to 0.96).

Of the customers in the last age group, 34 are 60 and over. That is too few to measure alone, so nothing here says how they are treated.

## How to read this

**The main question is whether people who would repay get the same chance in every group** (equal opportunity). The harm that weighs most here is refusing somebody who would have repaid. This is a choice ([ADR-007](adr/007-equal-opportunity-as-primary-metric.md)), and it leaves things out:

- It says nothing about people who did not repay. A group can be approved at a higher risk, which costs the lender money and may harm these customers. That is why the defaults among the approved are shown.
- It does not ask for equal approval rates. When more people of one group default, fewer of it are approved, and this metric calls that fair. Somebody may reasonably disagree.
- When groups default at different rates, a model cannot in general be equally well calibrated and equally generous for all of them. Improving one can make the other worse.

**The ratio of approval rates** has its limit of 0.80 from a rule of thumb of US employment practice. It is not a threshold in EU law, so it only ever causes a warning.

**There is no single fairness score.** One number would hide which group is treated worse, and by which measure.

## Limits

- **Selective labels.** The outcome is known only for people who already had a card. How people who were refused one would have repaid is unknown, and they may have been refused unequally.
- **One lender, one country, 2005.** Nothing here allows a conclusion about applicants in Germany or about today.
- **Two genders and three age groups** are all the data allows. Origin, disability, religion and other characteristics are not in it, so nothing is known about them.
- **Small groups.** The largest of many gaps tends to look larger than it is. The intervals show how much chance could change.
- **The model alone.** A person decides every case that is not approved automatically. Whether people treat groups equally is measured apart from this.
- Whoever publishes this report has measured it on a machine that holds the data. CI checks that it is complete, unchanged and judged by the committed limits. It cannot repeat the measurement.
