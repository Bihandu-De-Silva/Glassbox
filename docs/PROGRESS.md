# Progress

**Milestone:** M1, Walking skeleton. Next task: a small model and its hash-checked bundle.

**Done in M1**

- Domain types. A decision that is declined without a reviewer, or approved automatically despite a flag, cannot be built
- Policy settings from `configs/policy.yaml`, and service settings from `configs/service.yaml` and the environment. Mistakes are reported with the file and the key
- Feature registry with five features in `configs/features.yaml`, and the one feature builder for training and the service
- `glassbox data synth`, which writes invented applications with the quirks of the real file

**Done in M0**

- Python 3.12 project with dependency groups and a lock file
- One package per module, with the import rules of spec section 4.3 enforced and tested
- Ruff, mypy, pytest, import-linter, gitleaks and pip-audit behind `make check`
- Git hooks that block data files and secrets
- CI workflow with the `lint`, `test` and `security` jobs, green on GitHub
- ADR template and ADRs 001 to 013

**Decisions since the last update**

- Typer is the command-line library (ADR-014).
- The synthetic file holds the eight registered columns and `TARGET`. It has no `SK_ID_CURR` yet, because nothing uses it until the extra tables arrive in M3.
- Every number in the generator is an assumption. The base rate is about 8%, and gender has no effect on any other column, so the fairness gate gets a clean starting point for M5. Age has a small effect through employment length.
- The same seed gives the same file with the locked library versions. Line endings are fixed, so that Windows does not change it.
- The label "synthetic" is in the command output and the folder name, not inside the file, because an extra column or comment line would break the schema.
- `GLASSBOX_ENV` is `production` or `demo`, and `production` when it is not set, so that nothing runs in demo mode by accident.
- The feature builder refuses a raw table that still contains audit-only or unlisted columns. The caller selects `allowed_columns` first.
- A ratio with an income or price of zero is missing. A whole column that is absent is an error, not a missing value.
- The feature ranges are generous assumptions until M2 checks them on the real data.
- Reason groups `employment` and `loan_structure` are new. None of the four texts in spec section 8.2 is true for employment length, loan size against goods price, or contract type. M4 must add a reason code with an English and a German text for both.
- `pandas-stubs` is new in the `dev` group, because pandas has no types of its own.
- An `Application` holds only what the applicant states. External scores are left out, so that nobody can supply their own; how the service obtains them is open until M3.
- The policy thresholds, 0.15 and 0.22, are placeholders around the break-even of 0.182. M3 derives them from the `policy` split.
- The environment cannot override the policy file, because every decision records its version.
- PyYAML is now a direct dependency. It was already installed through other packages. Its type stubs are new in the `dev` group.
- `domain` and `config` may be imported by every module except `ui`, and `domain` by `config`. The table in spec section 4.3 leaves them out for `modeling`, `explain`, `fairness` and `monitoring`, which need the shared types.
- The `fairness-gate` CI job arrives with M5 and the `docker` job with M8, so that no job passes without checking anything.
- The Argon2, JWT and rate-limiter libraries are chosen when first needed.
- The LLM provider for letters is open until M7 (spec question Q5).

**Known problems**

- LightGBM 4.7.0 has an advisory without a fixed release, CVE-2026-92786: a crafted text model can corrupt memory during contribution prediction. M1 must check the bundle hashes before LightGBM opens the file, and no model from elsewhere may be loaded.
- Pillow 13.0.0, a dependency of Streamlit and Matplotlib, has CVE-2026-137940, also without a fix. It affects ImageMath, which this project does not use.
- Both are listed in the `Makefile` as reviewed exceptions. Any other advisory fails `make security`.
