# ADR-009: The LLM writes only one checked paragraph

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** section 10

## Context

A decision letter has legal and human weight. A language model writes fluent and kind text, but can state things that are not true.

## Decision

The model only turns approved reason texts into one connected paragraph, and only for final declines. It receives no name, amount, score, gender or age. Rule-based checks run on each result. After one failed retry, a template is used. Code or a person writes everything else.

## Alternatives

- **Let the model write the whole letter.** Rejected: an invented number or right could reach an applicant.
- **Templates only.** Kept as the fallback and for the demo. Safe, but stiff when several reasons are combined.

## Consequences

- The damage from a wrong sentence is limited.
- The system works without a provider or an API key.
- Rule-based checks cannot prove meaning, so an offline evaluation and an officer's preview are needed as well.
- The provider is replaceable, and is chosen in M7.
