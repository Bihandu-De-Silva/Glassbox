# ADR-016: PyJWT for sign-in tokens

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** sections 11.1, 12.3 (T1, T2), 12.4, 16.2

## Context

An applicant exchanges a reference and an access code for a token that opens one application for a short time. Staff tokens follow in M6. The same service creates and checks every token, so one secret key is enough, and no other system needs to read them.

## Decision

Use PyJWT, in the `serve` dependency group. Tokens are signed with HS256, last 15 minutes and carry only the reference, the role and two times. The signing key is derived from the audit key with HMAC, under a label of its own.

## Alternatives

- **joserfc.** Rejected: maintained and stricter by design, but it brings `cryptography` into the service image for key types that are not used here.
- **python-jose.** Rejected: its last release is from May 2025, and version 3.5.0 has known vulnerabilities.
- **Random tokens stored in the database.** Rejected: they could be withdrawn at any time, but every request would need a lookup, and expired ones a cleanup. The specification asks for signed tokens.
- **A second secret for signing.** Rejected: one more value to create and keep, while whoever can read one from the environment can read both.

## Consequences

- A token cannot be withdrawn before it expires. Fifteen minutes limits the damage.
- Changing the audit key signs everybody out. They can sign in again, because the stored hashes of the access codes do not depend on the key.
- PyJWT had many advisories in 2026. Most concern public keys, key sets and services that accept several algorithms. We accept exactly one algorithm and never read a key from a token, and pip-audit reports new ones.
- Signing by another system, such as the organisation's single sign-on, would need public keys and reopen this decision.
