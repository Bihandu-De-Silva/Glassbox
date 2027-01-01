# ADR-019: Invented sample accounts supply the account history

- **Status:** Accepted
- **Date:** 2026-12-31
- **Specification:** sections 4.4, 5.4, 11.1, 11.3, 13.2

## Context

The model uses six months of bills, payments and delays. A bank knows them. An applicant who types them in would have to enter about 20 numbers, and the service could not check one of them, so anybody could describe a better account than their own (ADR-018).

## Decision

An application names an account and the limit asked for, and nothing else. The service looks up the six months. In this project the accounts are invented and live in `configs/sample_accounts.yaml`. The page lists them, shows their history and says that it is simulated. The history that a decision was based on is stored with the application.

## Alternatives

- **Let the applicant type in six months.** Rejected: about 20 fields, and no way to check them.
- **Keep three months and the form of M2.** Rejected: the longer history says the most about repayment, and the figures would still be unchecked.
- **Take accounts from the real data.** Rejected: a row describes a real person, and no row may leave the training environment.

## Consequences

- The form has two fields, and a visitor sees several different cases without inventing numbers.
- Anybody can apply for any account. That is fine for invented ones. With real accounts, the applicant would sign in first and `GET /v1/sample-accounts` would not exist.
- An account may go on changing, so replaying a decision uses the stored copy and never looks the history up again.
- Migration 0004 stops when the database holds applications without a history. For the demo, delete `data/demo/` once.
