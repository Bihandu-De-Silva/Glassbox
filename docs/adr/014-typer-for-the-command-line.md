# ADR-014: Typer for the command line

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** sections 16.1, 16.2

## Context

The offline pipeline is run from a `glassbox` command that grows with each milestone: synthetic data now, then training, promotion, audits and replay. It needs nested commands, checked options and readable help.

## Decision

Use Typer. It belongs to the `core` dependency group, because both the training and the service environment need the command.

## Alternatives

- **argparse.** Rejected: it needs no dependency, but nested commands and type checks mean more code of our own.
- **Click.** Rejected: options would be declared in decorators and repeated in the function signature. Typer reads them from the type hints that mypy already checks.

## Consequences

- An option is one annotated parameter, and wrong values are refused before any code runs.
- Typer was already in the lock file through Evidently, so nothing new is installed for development. The service image gains Typer and Rich.
- Typer is still below version 1.0, so an update may change behaviour. It is pinned like every direct dependency.
- Local variables are switched off in error output, because they could show applicant data.
