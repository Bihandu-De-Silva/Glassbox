# ADR-012: Streamlit for v1, behind the API

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** sections 4.1, 13.4

## Context

The project needs pages for applicants, officers and auditors. Its value lies in decisions and evidence, not in front-end engineering.

## Decision

Build the interface in Streamlit. It uses the HTTP API only and imports no internal module, which import-linter checks.

## Alternatives

- **A JavaScript front end.** Not chosen for v1: more work and a second toolchain.
- **Server-rendered HTML.** Kept as the replacement for the applicant pages, if Streamlit cannot meet the accessibility checklist.
- **Streamlit calling Python code directly.** Rejected: it would bypass authentication and make replacement hard.

## Consequences

- Pages are quick to build.
- The API is complete, because the interface has no other way in.
- Streamlit limits control over accessibility. Gaps are recorded.
