# Progress

**Milestone:** M0, Foundation. Next: M1, Walking skeleton.

**Done**

- Python 3.12 project with dependency groups and a lock file
- One package per module, with the import rules of spec section 4.3 enforced and tested
- Ruff, mypy, pytest, import-linter, gitleaks and pip-audit behind `make check`
- Git hooks that block data files and secrets
- CI workflow with the `lint`, `test` and `security` jobs
- ADR template and ADRs 001 to 013

**Decisions since the last update**

- `domain` and `config` may be imported by every module except `ui`, and `domain` by `config`. The table in spec section 4.3 leaves them out for `modeling`, `explain`, `fairness` and `monitoring`, which need the shared types.
- The `fairness-gate` CI job arrives with M5 and the `docker` job with M8, so that no job passes without checking anything.
- The Argon2, JWT, command-line and rate-limiter libraries are chosen when first needed.
- The LLM provider for letters is open until M7 (spec question Q5).

**Still to confirm for M0**

- CI is green on GitHub after the first push

**Known problems**

- LightGBM 4.7.0 has an advisory without a fixed release, CVE-2026-92786: a crafted text model can corrupt memory during contribution prediction. M1 must check the bundle hashes before LightGBM opens the file, and no model from elsewhere may be loaded.
- Pillow 13.0.0, a dependency of Streamlit and Matplotlib, has CVE-2026-137940, also without a fix. It affects ImageMath, which this project does not use.
- Both are listed in the `Makefile` as reviewed exceptions. Any other advisory fails `make security`.
