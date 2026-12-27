# ADR-007: Equal opportunity as the primary fairness metric

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** sections 9.1, 9.4

## Context

When groups have different base rates, calibration and equal error rates cannot in general both hold. A priority has to be chosen and defended.

## Decision

The primary metric is equal opportunity: the approval rate among people who repaid, compared across groups. Calibration by group is a guardrail. The other metrics are reported, including those that look worse.

## Alternatives

- **Equal approval rates.** Reported, not primary: it ignores differences in repayment.
- **Calibration alone.** Kept as a guardrail: a calibrated model can still refuse many creditworthy people in one group.

## Consequences

- The gate targets the harm that concerns us most, refusing somebody who would have repaid.
- Outcomes exist only for loans that were granted, so the metric misses people who were refused in the past.
- Others may reasonably prefer a different priority. The report must make that visible.
