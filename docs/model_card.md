# Model card: risk of default of card customers

What the model is for, how good it is, and where it should not be trusted. `glassbox model report` writes the tables from the metrics of the bundle, and a test compares them, so no number in them is typed by hand.

> **State on 31 December 2026: in progress.** The fairness gate refuses the model, and the review by a person is not finished. The `test` split has not been opened. The final results come from it, once, before version 1.0.

## Purpose

The model estimates the probability that a card customer misses the next payment. A separate policy turns it into one of three recommendations. It may approve by itself, but it can only *propose* a decline, which a person decides ([ADR-005](adr/005-no-automated-declines.md)).

- **For:** showing how a credit decision can be explained, challenged, audited and reproduced
- **Not for:** real lending, any decision about a real person, or conclusions about applicants in Germany or the EU

The project is designed around the AI Act. That describes an intention and not a legal assessment.

## Data

30,000 card customers of one bank in Taiwan, April to October 2005, from the [UCI repository](https://doi.org/10.24432/C55S3H) (Yeh, 2009, CC BY 4.0). 22.1% defaulted. The [data card](data_card.md) has the details.

| Split | Customers | Used for |
|---|---|---|
| `train` | 18,000 | Fitting, the limits for extreme values and the ranges of usual cases |
| `valid` | 3,000 | Early stopping and choosing between 50 settings |
| `calib` | 3,000 | Turning scores into probabilities |
| `policy` | 3,000 | The thresholds, and every result on this page |
| `test` | 3,000 | Nothing yet |

## Features

Fifteen features from six months of bills, payments and repayment status. [configs/features.yaml](../configs/features.yaml) gives the reason for each. Gender, age, marital status and education are not among them. The limit that somebody asks for is not one either: the data cannot show what happens under a new limit, so a large raise goes to a person ([ADR-018](adr/018-card-customer-asks-for-a-limit.md)).

Thirteen features have a fixed direction. More months behind, for example, can only raise the risk. This keeps the model from telling somebody that paying more counted against them.

## Training

LightGBM without class weights or resampling, because both distort probabilities. A random search tries 50 combinations and keeps the one with the lowest log loss on `valid`. Training twice with the same data, configuration and seed gives the same model.

## Results

Each step has to justify itself against the one before. All of them are measured on the 3,000 customers of the `policy` split, with 95% bootstrap intervals. Profit is per applicant, as a share of the amount lent, if everybody below break-even is approved. The unrestricted model exists only to be measured.

<!-- table: ladder -->
| Metric | Constant | Logistic regression | **LightGBM (candidate)** | Unrestricted |
| --- | --- | --- | --- | --- |
| ROC-AUC | 0.500 (0.500 to 0.500) | 0.757 (0.734 to 0.777) | 0.767 (0.745 to 0.786) | 0.779 (0.758 to 0.797) |
| PR-AUC | 0.221 (0.205 to 0.236) | 0.520 (0.482 to 0.564) | 0.539 (0.500 to 0.583) | 0.557 (0.517 to 0.597) |
| Brier score | 0.1722 (0.1634 to 0.1807) | 0.1394 (0.1306 to 0.1479) | 0.1361 (0.1280 to 0.1445) | 0.1345 (0.1265 to 0.1428) |
| Log loss | 0.5282 (0.5085 to 0.5475) | 0.4464 (0.4239 to 0.4688) | 0.4349 (0.4143 to 0.4571) | 0.4288 (0.4080 to 0.4501) |
| Calibration error | 0.0002 (0.0002 to 0.0172) | 0.0171 (0.0150 to 0.0366) | 0.0156 (0.0131 to 0.0353) | 0.0237 (0.0176 to 0.0379) |
| Expected profit | 0.0000 (0.0000 to 0.0000) | 0.0240 (0.0191 to 0.0289) | 0.0226 (0.0171 to 0.0277) | 0.0239 (0.0191 to 0.0283) |
| Approved below break-even | 0.0% (0.0% to 0.0%) | 64.7% (63.0% to 66.4%) | 63.1% (61.4% to 64.9%) | 59.3% (57.5% to 61.0%) |
| Default rate among these | none | 11.4% (10.1% to 12.8%) | 11.7% (10.3% to 13.3%) | 10.9% (9.4% to 12.3%) |
<!-- end: ladder -->

Accuracy is missing on purpose: always predicting "no default" gives about 78%.

### Targets

| Target | Result |
|---|---|
| ROC-AUC of at least 0.70, and a search for leakage above 0.82 | Met: 0.767 |
| Brier score and log loss better than a constant | Met |
| Calibration error of at most 0.01, or no more than chance | Above 0.01 at 0.016, and within what chance alone can cause (0.024) |
| Expected profit better than logistic regression | **Missed.** It is 0.0014 lower, with an interval from 0.0034 lower to 0.0005 higher |

LightGBM ranks customers a little better than the logistic regression, by 0.011 ROC-AUC (0.002 to 0.020). At the one threshold that decides about profit, this does not help. The logistic regression is a fair alternative, and simpler to explain. LightGBM stays the candidate because its directions are guaranteed and it handles missing values without help.

### The price of restraint

What the candidate gives up by following its rules. Each number is the model without the rule minus the candidate, on the same customers:

<!-- table: restraint -->
| Model without the rule | ROC-AUC | PR-AUC | Expected profit |
| --- | --- | --- | --- |
| Every column, no directions | +0.0111 (+0.0023 to +0.0202) | +0.0175 (+0.0048 to +0.0277) | +0.0013 (-0.0014 to +0.0038) |
| Same features, no directions | +0.0022 (-0.0034 to +0.0085) | +0.0019 (-0.0075 to +0.0114) | +0.0012 (-0.0007 to +0.0031) |
| Same features, no direction for limit use | +0.0024 (-0.0020 to +0.0069) | +0.0053 (-0.0010 to +0.0125) | +0.0008 (-0.0005 to +0.0023) |
<!-- end: restraint -->

A model that sees every column, with gender and age, and follows no direction ranks slightly better. Its gain in profit is too uncertain to claim. This says what all rules cost together. It does not say what gender or age alone are worth, because the unrestricted model also gets marital status, education and all raw amounts. It also says nothing about whether the candidate treats groups equally: other features can carry information about them, and the [section on fairness](#fairness) looks at that.

The directions alone cost almost nothing. One of them is known to be wrong for some people: customers who use the least of their limit default more often than the next fifth (21.8% against 15.0% of `train`).

### How much one input decides

The latest repayment status, `PAY_0`, says how many months behind an account is now. Trained without it, the same model reaches:

<!-- table: latest_status -->
| Metric | Without it | Minus the candidate |
| --- | --- | --- |
| ROC-AUC | 0.744 | -0.024 (-0.034 to -0.014) |
| PR-AUC | 0.505 | -0.035 (-0.059 to -0.013) |
| Brier score | 0.1430 | +0.0069 (+0.0038 to +0.0101) |
| Log loss | 0.4525 | +0.0176 (+0.0101 to +0.0251) |
| Calibration error | 0.0183 | +0.0026 (-0.0116 to +0.0136) |
| Expected profit | 0.0214 | -0.0012 (-0.0043 to +0.0018) |
| Approved below break-even | 54.4% | -8.7% (-9.9% to -7.5%) |
| Default rate among these | 11.0% | -0.6% (-1.6% to +0.3%) |
<!-- end: latest_status -->

Differences in percent are percentage points. The model leans on this one input more than on gender, age and every other denied column together would help it.

An officer should know when it made a result almost alone. In 10% of the proposed declines on `policy`, it supplies more than half of everything that raised the risk; in the median case, it is 6%. Such a case will be marked for staff, and not for the applicant. The share counts only the feature that is this status and nothing else. The longest delay and the number of months with a delay contain it too, so the true share is higher.

### Calibration

"10% risk" should mean that 10% default. Four methods were fitted on `calib`:

<!-- table: calibration -->
| Method | Error | Brier score | Log loss | Distinct scores |
| --- | --- | --- | --- | --- |
| isotonic | 0.0153 | 0.1369 | 0.4685 | 51 |
| none | 0.0193 | 0.1363 | 0.4353 | 2,627 |
| sigmoid on log-odds | 0.0156 | 0.1361 | 0.4349 | 2,627 |
| sigmoid on probabilities | 0.0156 | 0.1361 | 0.4349 | 2,627 |
<!-- end: calibration -->

The sigmoid on log-odds is used ([ADR-006](adr/006-platt-calibration-by-default.md)). In ten groups of customers, from the lowest risk to the highest:

![Predicted against observed default rate in ten groups](reliability.svg)

<!-- table: reliability -->
| Customers | Predicted | Observed |
| --- | --- | --- |
| 300 | 6.4% | 6.7% (4.4% to 10.1%) |
| 300 | 8.3% | 6.7% (4.4% to 10.1%) |
| 300 | 10.3% | 11.3% (8.2% to 15.4%) |
| 300 | 12.0% | 13.0% (9.7% to 17.3%) |
| 300 | 13.8% | 11.3% (8.2% to 15.4%) |
| 300 | 16.2% | 18.3% (14.4% to 23.1%) |
| 300 | 19.2% | 17.7% (13.8% to 22.4%) |
| 300 | 27.3% | 23.7% (19.2% to 28.8%) |
| 300 | 41.8% | 43.3% (37.8% to 49.0%) |
| 300 | 69.3% | 69.0% (63.6% to 74.0%) |
<!-- end: reliability -->

## Thresholds

An approval breaks even when the margin earned equals the loss expected. The margin of 10% and the loss of 45% are **assumptions**, not facts about any lender. They give a break-even of 0.182. The band around it is widened until about 10% of cases are borderline, which stands for the time that people have.

<!-- table: lanes -->
| Lane | Share of cases | Default rate |
| --- | --- | --- |
| Approved automatically | 56.4% | 10.3% (9.0% to 11.9%) |
| Borderline | 10.3% | 20.1% (16.0% to 24.9%) |
| Proposed for decline | 33.3% | 42.7% (39.7% to 45.8%) |
<!-- end: lanes -->

**More than four in ten cases need a person,** because each proposed decline does too. The thresholds were chosen on the same split, so the default rates are slightly optimistic. The result depends strongly on the assumptions:

<!-- table: sensitivity -->
| Assumed margin | Assumed loss | Break-even | Thresholds | Approved automatically | Borderline | Proposed for decline | Default rate among approved |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 5% | 30% | 0.143 | 0.132 to 0.154 | 42% | 10% | 48% | 9.8% (8.3% to 11.6%) |
| 5% | 45% | 0.100 | 0.091 to 0.109 | 19% | 10% | 71% | 6.4% (4.7% to 8.8%) |
| 5% | 60% | 0.077 | 0.069 to 0.085 | 6% | 10% | 83% | 7.7% (4.7% to 12.4%) |
| 10% | 30% | 0.250 | 0.205 to 0.294 | 68% | 10% | 22% | 11.7% (10.4% to 13.2%) |
| 10% | 45% | 0.182 | 0.166 to 0.198 | 56% | 10% | 33% | 10.3% (9.0% to 11.9%) |
| 10% | 60% | 0.143 | 0.132 to 0.154 | 42% | 10% | 48% | 9.8% (8.3% to 11.6%) |
| 15% | 30% | 0.333 | 0.266 to 0.401 | 74% | 10% | 15% | 12.6% (11.3% to 14.1%) |
| 15% | 45% | 0.250 | 0.205 to 0.294 | 68% | 10% | 22% | 11.7% (10.4% to 13.2%) |
| 15% | 60% | 0.200 | 0.174 to 0.226 | 60% | 10% | 30% | 11.1% (9.7% to 12.6%) |
<!-- end: sensitivity -->

A case also goes to a person, at any risk, when one of its features lies beyond what about one in a thousand training customers had in that direction, when more than a quarter of its features are missing, or when the limit asked for is more than 50% above the present one.

## Explanations

A person who is not approved gets up to four reasons and up to three changes that would have led to approval. Both come from this model, and `glassbox model promote` refuses it when any of them is wrong. It takes customers of the `policy` split, a third from each lane, and checks for each of them:

<!-- table: explanations -->
| Check | Passed, of 500 cases |
| --- | --- |
| Contributions add up to the score | 500 |
| Every alternative leads to approval | 500 |
| Only the payment and the delay change, and the features follow | 500 |
| The same case gets the same explanation | 500 |
| Every reason has a sentence in both languages | 500 |
| None is found only where none exists | 500 |
<!-- end: explanations -->

Each check asks the model again, or works out the result in another way. Two things can change in an alternative: a larger latest payment, and fewer months behind. In this sample, such a change would have been enough for:

<!-- table: alternatives -->
| Lane | Cases | With an alternative | Share |
| --- | --- | --- | --- |
| Borderline | 166 | 105 | 63% |
| Proposed for decline | 166 | 31 | 19% |
<!-- end: alternatives -->

For most people who are proposed for a decline, nothing they could have done in the latest month would have been enough. Five of the six months are over, and they count too. The page says so instead of inventing advice.

The reasons say what raised the risk in the eyes of the model. They do not prove a cause: paying more may or may not make somebody a safer customer.

## Fairness

**The model does not pass its own fairness gate, so it is not promoted.** Each customer who repaid should have the same chance of being approved. In this table, "gap" is the largest difference between two groups:

<!-- table: fairness -->
| Groups by | Lowest approval | Highest approval | Gap in points | Limit |
| --- | --- | --- | --- | --- |
| Gender | men | women | 2.3 (-1.4 to 6.2) | 5 |
| Age | under 30 | 30 to 44 | 4.7 (0.2 to 8.7) | 5 |
| Gender and age together | men under 30 | women 30 to 44 | 8.0 (1.2 to 15.3) | 5 |
<!-- end: fairness -->

Gender alone and age alone stay within the limit. Both together do not. The predicted risk also differs from the observed one by more than 2 points in three groups. Five ways to reduce the gap were compared, and none that the service may use is enough ([ADR-020](adr/020-keep-the-model-and-the-limits.md)). The [fairness report](fairness_report.md) has every group, every metric and the reasons behind the limits.

## Limits

- One bank, one country and seven months in 2005. Nothing here transfers to today's customers.
- The outcome is a missed payment in the next month, not a loan that is never repaid.
- The data has only customers who already had a card. How rejected applicants would have behaved is unknown.
- It has no income, employment or debts elsewhere.
- Unusual cases are recognised by one feature at a time. A strange combination of ordinary values is not noticed.
- The intervals show the uncertainty of measuring on 3,000 customers. They do not show how the model would change with other training data.

## Not finished

- **A model that treats groups equally enough** to be promoted. The fairness gate is finished, and this model does not pass it
- **Human review** (M6): an officer cannot decide a case yet
- **Final results** (M9): one look at the `test` split

## Files

- [model_metrics.json](model_metrics.json), [price_of_restraint.json](price_of_restraint.json) and [fairness.json](fairness.json) hold every number above, as aggregates.
- The model itself is not in the repository. `glassbox data prepare` and `glassbox model train` create it, and `glassbox model promote` judges it.
