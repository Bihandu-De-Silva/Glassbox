# ADR-013: Grid search for counterfactuals, DiCE as benchmark

- **Status:** Accepted. ADR-018 replaces the two inputs, amount and term, by the latest payment and the months behind; the method stays
- **Date:** 2026-12-27
- **Specification:** sections 8.3, 8.4, Appendix B

## Context

Applicants can act on only two inputs, the amount and the repayment term. On 60 synthetic cases, 59 of them solvable, a grid solved all 59, while DiCE 0.12 with its genetic method solved 42 and returned 5 suggestions that did not change the outcome.

## Decision

Search a grid of amounts and terms through the real feature builder, and re-score every candidate. Keep DiCE as an offline benchmark, repeated on the real model in M4.

## Alternatives

- **DiCE in production.** Rejected: a missed solution tells an applicant that nothing would have helped when something would.
- **Optimisation on the model's inputs.** Rejected: derived features would no longer match the raw inputs.

## Consequences

- "None found" has an exact meaning: no combination on the grid leads to approval.
- Every suggestion is valid by construction.
- A grid grows too quickly beyond about four inputs, so more actionable inputs would reopen this decision.
