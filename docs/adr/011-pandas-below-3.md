# ADR-011: pandas below version 3

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** sections 16.2, Appendix B

## Context

In the integration check on 27 December 2026, Evidently 0.7.23 failed on import with pandas 3.1.2 and worked with 2.3.3.

## Decision

Pin pandas to 2.3.3 in every dependency group, and keep it below 3.

## Alternatives

- **pandas 3 without Evidently.** Rejected: monitoring would need another library or our own code.
- **A separate environment for monitoring.** Rejected: two versions of pandas could treat the same data differently.

## Consequences

- One version of pandas in the whole project.
- New features of pandas 3 are not available.
- Review this when an Evidently release supports pandas 3.
