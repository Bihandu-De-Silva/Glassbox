# ADR-002: Model bundle in open formats, without pickle

- **Status:** Accepted
- **Date:** 2026-12-27
- **Specification:** sections 6.4, 12.3 (T4)

## Context

The offline plane hands a trained model to the online service. Loading a pickle or joblib file can execute arbitrary code, and its content cannot be reviewed.

## Decision

A bundle is a folder of text, JSON and YAML files: the LightGBM native text model, calibrator coefficients, registry, policy, metrics and a manifest with the SHA-256 of every file. The service checks every hash before loading and refuses to start on a mismatch.

## Alternatives

- **pickle or joblib.** Rejected: unsafe to load, and tied to library versions.
- **ONNX.** Not chosen: safe, but harder to inspect and one more conversion to verify.
- **Loading from the MLflow registry.** Not chosen: the service would depend on a tracking server.

## Consequences

- Bundles can be read, compared and archived with ordinary tools.
- A changed file stops the service instead of silently changing decisions.
- The calibrator must be simple enough to store as coefficients.
- An open format is safer than pickle, not harmless: LightGBM 4.7.0 has an unfixed advisory for crafted text models (CVE-2026-92786). Hashes are therefore checked before LightGBM opens the file, and only our own bundles are loaded.
- Hashes detect changes, but do not prove who made the bundle.
