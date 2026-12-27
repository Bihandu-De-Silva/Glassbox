# ADR-003: Synthetic data for the demo and CI

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** section 5.7

## Context

The Kaggle data needs an account and has terms that limit sharing. A visitor should be able to run the project without either, and CI has no access to the data.

## Decision

A generator creates fake data with the same schema. It is written from public knowledge of the schema and is not fitted to the real rows. Tests, CI and the default demo use only this data. An option plants a known disparity, to test the fairness gate.

## Alternatives

- **Commit a sample of the real data.** Rejected: it would share data whose terms limit that.
- **Fit a generative model to the real data.** Rejected: it could leak real rows, and the terms may cover the result.

## Consequences

- Anyone can run the tests and the demo.
- The planted disparity gives the fairness gate a known right answer.
- Results on synthetic data say nothing about real performance, and must be labelled.
- The generator has to follow changes to the schema.
