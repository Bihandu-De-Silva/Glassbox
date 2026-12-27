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
