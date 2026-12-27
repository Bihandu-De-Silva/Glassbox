# ADR-010: SQLite first

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** section 11.3

## Context

The service needs transactions, constraints and triggers. It has one writer, the API process, and should run after a single command.

## Decision

Use SQLite in WAL mode through SQLAlchemy and Alembic, and keep SQL portable.

## Alternatives

- **PostgreSQL from the start.** Postponed: a server to run and secure, without a present need.
- **Files or a document store.** Rejected: the decision and its audit event must be written in one transaction.

## Consequences

- Nothing to install or operate, and tests use a temporary file.
- Only one process may write.
- Move to PostgreSQL when there is a second writer or a hosted deployment with real concurrency.
