# ADR-006: Platt calibration by default

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** section 6.2

## Context

The policy compares a probability with a threshold, so probabilities must be calibrated. Isotonic calibration creates plateaus: in the integration check it reduced 3,978 distinct scores to 34. On a plateau, a small improvement by the applicant changes nothing.

## Decision

Use Platt scaling, a sigmoid fitted on the `calib` split. Report isotonic calibration as a comparison.

## Alternatives

- **Isotonic calibration.** Not the default, because its plateaus damage counterfactuals.
- **No calibration.** Rejected: the policy would act on numbers that are not probabilities.

## Consequences

- Scores keep their order and stay distinct.
- The calibrator is two coefficients, which suits the bundle format.
- A sigmoid cannot correct every shape of miscalibration. If the calibration target is missed, this decision is reopened.

## Confirmed with the real data

On 31 December 2026 all methods were fitted on `calib` and measured on the 3,000 rows of `policy`:

| Method | Calibration error | Brier score | Log loss | Distinct scores |
|---|---|---|---|---|
| No calibration | 0.0193 | 0.1363 | 0.4353 | 2,627 |
| **Sigmoid on log-odds (chosen)** | 0.0156 | 0.1361 | 0.4349 | 2,627 |
| Sigmoid on probabilities, scikit-learn's way | 0.0156 | 0.1361 | 0.4349 | 2,627 |
| Isotonic | 0.0153 | 0.1369 | 0.4685 | 51 |

The sigmoid stays. Isotonic calibration has no useful advantage in calibration error, a higher log loss because it gives some customers a probability of 0 or 1, and 51 plateaus instead of 2,627 scores.

The target of 0.01 is missed. With 3,000 rows a perfectly calibrated model exceeds 0.024 in 5% of samples, so the measured error does not show that the model is badly calibrated. It does not show the opposite either.

![Predicted against observed default rate in ten groups](../reliability.svg)

The numbers behind the chart are under `reliability` in [model_metrics.json](../model_metrics.json).
