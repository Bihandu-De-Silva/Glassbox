# ADR-004: Feature registry that denies by default

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** section 5.4

## Context

The raw data has 122 columns. Some are protected attributes, many are proxies for them, and others cannot be justified to an applicant. A list of forbidden columns fails silently when one is forgotten.

## Decision

Every raw column has a status in `configs/features.yaml`, and a column that is not listed cannot be used. Gender and age are for auditing only. They live in a separate vault that only `glassbox.data.audit_vault` can open.

## Alternatives

- **A list of denied columns.** Rejected: a forgotten column would be used.
- **Use every column and correct bias afterwards.** Rejected: decisions could not be justified to an applicant. Such a model is trained only as a benchmark, to measure the price of restraint.

## Consequences

- A protected attribute cannot slip in by accident.
- Every feature has a written rationale.
- Some predictive signal is lost. The loss is measured and published.
- Remaining features may still act as proxies, so the fairness audit stays necessary.
