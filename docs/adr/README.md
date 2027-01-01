# Architecture decision records

Each record explains one decision: the context, the choice, the alternatives and what it costs. A decision may be changed by a new record, never by editing silently. To add one, copy [the template](000-template.md) and use the next number.

| ADR | Decision | Status |
|---|---|---|
| [001](001-modular-monolith.md) | Modular monolith | Accepted |
| [002](002-open-format-model-bundle.md) | Model bundle in open formats, without pickle | Accepted |
| [003](003-synthetic-data-for-demo-and-ci.md) | Synthetic data for the demo and CI | Accepted |
| [004](004-deny-by-default-feature-registry.md) | Feature registry that denies by default | Accepted |
| [005](005-no-automated-declines.md) | No automated declines | Accepted |
| [006](006-platt-calibration-by-default.md) | Platt calibration by default | Accepted |
| [007](007-equal-opportunity-as-primary-metric.md) | Equal opportunity as the primary fairness metric | Accepted |
| [008](008-no-group-specific-thresholds.md) | No group-specific thresholds | Accepted |
| [009](009-llm-writes-one-checked-paragraph.md) | The LLM writes only one checked paragraph | Accepted |
| [010](010-sqlite-first.md) | SQLite first | Accepted |
| [011](011-pandas-below-3.md) | pandas below version 3 | Accepted |
| [012](012-streamlit-behind-the-api.md) | Streamlit for v1, behind the API | Accepted |
| [013](013-grid-search-for-counterfactuals.md) | Grid search for counterfactuals, DiCE as benchmark | Accepted; its inputs changed with 018 |
| [014](014-typer-for-the-command-line.md) | Typer for the command line | Accepted |
| [015](015-argon2-cffi-for-access-codes.md) | argon2-cffi for access codes | Accepted |
| [016](016-pyjwt-for-sign-in-tokens.md) | PyJWT for sign-in tokens | Accepted |
| [017](017-default-of-credit-card-clients.md) | Default of Credit Card Clients instead of Home Credit | Accepted |
| [018](018-card-customer-asks-for-a-limit.md) | A card customer asks for a credit limit | Accepted |
| [019](019-sample-accounts-supply-the-history.md) | Invented sample accounts supply the account history | Accepted |
| [020](020-keep-the-model-and-the-limits.md) | Keep the model as it is, and the fairness limits too | Accepted |
