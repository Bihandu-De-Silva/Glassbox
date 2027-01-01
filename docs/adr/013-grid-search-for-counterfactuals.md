# ADR-013: Grid search for counterfactuals, DiCE as benchmark

- **Status:** Accepted, and confirmed on the real model in M4. ADR-018 replaces the two inputs, amount and term, by the latest payment and the months behind; the method stays
- **Date:** 2026-12-27
- **Specification:** sections 8.3, 8.4, Appendix B

## Context

Applicants can act on only two inputs, the amount and the repayment term. On 60 synthetic cases, 59 of them solvable, a grid solved all 59, while DiCE 0.12 with its genetic method solved 42 and returned 5 suggestions that did not change the outcome.

## Decision

Search a grid of amounts and terms through the real feature builder, and re-score every candidate. Keep DiCE as an offline benchmark, repeated on the real model in M4.

## Result on the real model

`glassbox model compare-dice` asked both methods about 60 randomly chosen customers of the `policy` split who were not approved. Both could change the same two inputs within the same limits, and the bundle scored every suggestion again ([`dice_comparison.json`](../dice_comparison.json)).

| | Grid | DiCE 0.12, genetic |
|---|---|---|
| Solvable cases solved (16) | 16 | 8 |
| Suggestions that did not change the outcome | 0, by construction | 0 |
| Stopped after 10 seconds without an answer | 0 | 44 |
| Mean time per case | 0.09 s | 7.8 s |

- "Solvable" means that the grid found a way. DiCE found none in the other 44 cases either.
- DiCE begins with random rows and draws until enough of them lead to approval. When nothing does, it never ends, so it cannot say "none found". The time limit is ours.
- The eight cases it missed all ran into that limit. With more time it might solve some of them.
- Where both found a way, the smallest change was equally large.
- The comparison is kind to DiCE: it saw two plain numbers, without the missing values and categories it cannot handle.

## Alternatives

- **DiCE in production.** Rejected: a missed solution tells an applicant that nothing would have helped when something would.
- **Optimisation on the model's inputs.** Rejected: derived features would no longer match the raw inputs.

## Consequences

- "None found" has an exact meaning: no combination on the grid leads to approval.
- Every suggestion is valid by construction.
- A grid grows too quickly beyond about four inputs, so more actionable inputs would reopen this decision.
