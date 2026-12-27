# ADR-005: No automated declines

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** sections 7.2, 7.3

## Context

Automated refusal of credit is the textbook case for GDPR Article 22, and EU consumer credit law gives applicants a right to human intervention. Errors are also unequal: a wrong decline stays invisible unless somebody looks.

## Decision

The system may approve by itself, but may only propose a decline. A person confirms or overturns each one with a written rationale. A database constraint requires a reviewer on every declined or upheld case.

## Alternatives

- **Automate both outcomes.** Rejected for the reasons above.
- **Review every case.** Rejected: it uses attention on clear approvals and leaves less for difficult cases.
- **Enforce the rule only in the API.** Rejected: one bug could bypass it.

## Consequences

- Every adverse decision has a responsible person.
- Review capacity becomes a design limit, and sets the width of the borderline band.
- Oversight can become nominal, so override rate and time per case are tracked.
- Declined applicants wait longer than approved ones.
