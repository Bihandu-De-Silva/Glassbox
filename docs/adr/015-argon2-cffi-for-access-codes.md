# ADR-015: argon2-cffi for access codes

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** sections 11.2, 12.3 (T3), 16.2

## Context

An applicant receives a one-time access code, and the database keeps only its Argon2id hash. Python has no Argon2 in its standard library, so a dependency is needed. Staff passwords will need the same in M6.

## Decision

Use argon2-cffi, in the `serve` dependency group. Access codes use the smallest settings that OWASP recommends: 19 MiB of memory, two passes, one thread.

## Alternatives

- **pwdlib.** Rejected: it is a layer over argon2-cffi that helps to move between hash formats. There is only one here.
- **cryptography.** Rejected: it offers the bare function. argon2-cffi also handles the salt and the text format that carries the settings.
- **A plain or keyed hash.** It would be enough for a random code of 160 bits, which nobody can guess. The specification asks for Argon2id, and one method for codes and passwords leaves less room for mistakes.

## Consequences

- The settings are part of every hash, so they can be raised later without breaking old ones.
- Every submission needs 19 MiB for a moment. The library default of 64 MiB would make it easier to exhaust the memory through a public endpoint, and protects a random code no better.
- M6 must choose stronger settings for passwords, because people choose those themselves.
