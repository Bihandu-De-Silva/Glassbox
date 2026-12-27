# ADR-001: Modular monolith

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** sections 4.1, 4.2

## Context

One person maintains the system, one model runs at a time, and traffic is that of a demo. The design still needs clear responsibilities, so that each part can be tested and audited alone.

## Decision

Build one deployable service and one command-line pipeline in a single package, `glassbox`, with one sub-package per module. import-linter enforces which module may import which.

## Alternatives

- **Microservices.** Rejected: network failures and deployment work, without solving a problem we have.
- **One package without enforced boundaries.** Rejected: boundaries that nothing checks do not last.

## Consequences

- One repository, one test run and one version to reason about.
- A module can be extracted later, because its dependencies are explicit.
- All online modules scale and fail together.
- A new dependency between modules needs a visible change to the import rules.
