# ADR-008: No group-specific thresholds

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** section 9.3

## Context

Different thresholds for each group can close a fairness gap. They need gender or age at the moment of decision.

## Decision

Every applicant faces the same thresholds. Fairlearn's `ThresholdOptimizer` is used only in analysis, to show what is theoretically reachable, and cannot be deployed.

## Alternatives

- **Thresholds per group.** Rejected: direct different treatment, and it requires collecting gender or age from applicants.
- **Mitigation during training.** Allowed: reweighing and similar methods need the attributes only while training.

## Consequences

- The application form never asks for gender or age.
- Two applicants with the same inputs get the same recommendation.
- Some reachable reduction of the gap is given up. The mitigation study shows how much ([ADR-020](020-keep-the-model-and-the-limits.md)).
